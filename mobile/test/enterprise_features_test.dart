import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tongxing_plan/app_theme.dart';
import 'package:tongxing_plan/main.dart';
import 'package:tongxing_plan/online_room.dart';
import 'package:tongxing_plan/trip_session.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('v0.5 scoring, negotiation & contingency engine', () {
    test('scores candidates on conflict reduction and similarity, and tallies votes', () async {
      final session = await TripSession.fromAsset();
      final s01 = session.scoreCandidate(session.candidate('c01'));
      final s02 = session.scoreCandidate(session.candidate('c02'));
      final s03 = session.scoreCandidate(session.candidate('c03'));

      expect(s02.totalScore, greaterThan(s01.totalScore));
      expect(s02.totalScore, greaterThan(s03.totalScore));
      expect(s02.conflictScore, 50);
      expect(s01.conflicts, isNotEmpty);

      // Force all candidates into conflict -> allCandidatesConflicting + diagnostics
      session.updateBudget('m01', 4000);
      expect(session.allCandidatesConflicting, isTrue);
      expect(session.conflictDiagnostics(), isNotEmpty);

      // Vote tally: tie vs majority
      final tie = PlanScoring.tallyVotes({'c02': 2, 'c03': 2});
      expect(tie.isTie, isTrue);
      expect(tie.winnerId, isNull);

      final win = PlanScoring.tallyVotes({'c02': 3, 'c03': 1});
      expect(win.isTie, isFalse);
      expect(win.winnerId, 'c02');
      expect(win.topVotes, 3);
    });

    test('supports negotiation messages, shortlist, majority selection, and multi-scenario contingencies', () async {
      final session = await TripSession.fromAsset();

      session.addMessage('我预算可以适当放宽 ¥10', topic: '预算调整');
      expect(session.messages, hasLength(1));
      expect(session.messages.single.authorName, '甲');

      session.toggleShortlist('c02');
      expect(session.organizerShortlistIds, contains('c02'));

      session.submitAllPending();
      for (final id in ['m01', 'm02', 'm03']) {
        session.setActiveMember(id);
        session.toggleVote('c02');
      }
      session.setActiveMember('m04');
      session.toggleVote('c03');
      session.setActiveMember('m01');

      expect(session.selectMajorityWinner(), isTrue);
      expect(session.selectedCandidateId, 'c02');

      session.confirmAllPending();
      expect(session.startTrip(), isTrue);

      for (final scenario in [
        EmergencyScenario.venueClosure,
        EmergencyScenario.transitDisruption,
        EmergencyScenario.memberDelay,
      ]) {
        final preview = session.previewEmergency(scenario);
        expect(preview, isNotNull);
        expect(session.applyEmergency(), isTrue);
      }
      expect(session.currentVersion, 'v4');
      expect(session.emergencyAuditLog, hasLength(3));
    });
  });

  group('RoomApiClient v0.5 endpoints', () {
    test('calls vote, selection, confirmations, and reopen with expected payloads', () async {
      final requests = <String>[];
      final client = RoomApiClient(
        client: MockClient((req) async {
          requests.add('${req.method} ${req.url.path}');
          if (req.url.path.endsWith('/votes/me')) {
            expect(jsonDecode(req.body), {
              'candidate_batch_id': 'b1',
              'candidate_id': 'c02',
            });
            return _json(_snapshotJson(phase: 'candidates', myVote: 'c02'));
          }
          if (req.url.path.endsWith('/selection')) {
            expect(jsonDecode(req.body), {
              'candidate_batch_id': 'b1',
              'candidate_id': 'c02',
              'expected_plan_version': null,
            });
            return _json({
              'room_id': 'r1',
              'phase': 'confirming',
              'selected_plan': {'candidate_id': 'c02', 'version': 'v1'},
              'locked_plan': null,
              'confirmation_progress': {
                'mode': 'member_confirmation',
                'confirmed_member_ids': <String>[],
                'required_count': 4,
              },
            });
          }
          if (req.url.path.endsWith('/confirmations')) {
            expect(jsonDecode(req.body), {'candidate_id': 'c02', 'version': 'v1'});
            return _json({
              'room_id': 'r1',
              'phase': 'confirming',
              'selected_plan': {'candidate_id': 'c02', 'version': 'v1'},
              'locked_plan': null,
              'confirmation_progress': {
                'mode': 'member_confirmation',
                'confirmed_member_ids': ['m01'],
                'required_count': 4,
              },
              'accepted_new': true,
            });
          }
          if (req.url.path.endsWith('/reopen')) {
            expect(jsonDecode(req.body), {'candidate_batch_id': 'b1'});
            return _json(_snapshotJson(phase: 'collecting'));
          }
          return _json(_snapshotJson(phase: 'candidates'));
        }),
        baseUrl: 'https://example.com',
      );

      final voted = await client.voteCandidate(
        'r1',
        'tok',
        candidateBatchId: 'b1',
        candidateId: 'c02',
      );
      expect(voted.voting?.myCandidateId, 'c02');

      final sel = await client.selectCandidate(
        'r1',
        'tok',
        candidateBatchId: 'b1',
        candidateId: 'c02',
      );
      expect(sel['phase'], 'confirming');

      final conf = await client.confirmPlan(
        'r1',
        'tok',
        candidateId: 'c02',
        version: 'v1',
      );
      expect(conf['accepted_new'], isTrue);

      final reopened = await client.reopenRoom(
        'r1',
        'tok',
        candidateBatchId: 'b1',
      );
      expect(reopened.phase, 'collecting');

      expect(requests, [
        'PUT /api/v0.1/rooms/r1/votes/me',
        'POST /api/v0.1/rooms/r1/selection',
        'POST /api/v0.1/rooms/r1/confirmations',
        'POST /api/v0.1/rooms/r1/reopen',
      ]);
    });
  });

  testWidgets('LandingPage renders v1.0 brand icon and enriched home elements', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final session = (await tester.runAsync(TripSession.fromAsset))!;
    await tester.pumpWidget(MaterialApp(home: HomeScreen(session: session)));

    expect(find.byType(AppBrandMark), findsOneWidget);
    final images = tester.widgetList<Image>(find.byType(Image)).toList();
    expect(images, hasLength(1));
    expect(
      (images.single.image as AssetImage).assetName,
      'assets/app-icon.png',
    );
    expect(find.text('测试 $fieldBuildVersion'), findsOneWidget);
    expect(find.text('快捷入口'), findsOneWidget);
    expect(find.text('当前离线样例概览'), findsOneWidget);
    expect(find.text('开始计划'), findsOneWidget);
  });

  testWidgets('OnlineRoomPage supports 4-tab voting, selection, confirmation, contingency & negotiation', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({'room.server.v101': 'http://localhost:8000/api/v0.1'});
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final store = await SharedPreferencesRoomIdentityStore.create();
    await store.saveIdentity(
      RoomIdentity.fromResponse({
        'room_id': 'r1',
        'invite_code': 'XYZ789',
        'member': {
          'member_id': 'm01',
          'display_name': '甲',
          'role': 'organizer',
        },
        'member_token': 'tok-1',
      }, tripDate: '2026-11-28'),
    );

    var phase = 'candidates';
    String? myVote;
    Map<String, dynamic>? selectedPlan;
    final confirmedIds = <String>[];

    final client = MockClient((req) async {
      if (req.method == 'PUT' && req.url.path.endsWith('/votes/me')) {
        myVote = 'c02';
        return _json(_snapshotJson(phase: phase, myVote: myVote));
      }
      if (req.method == 'POST' && req.url.path.endsWith('/selection')) {
        phase = 'confirming';
        selectedPlan = {'candidate_id': 'c02', 'version': 'v1'};
        return _json({
          'room_id': 'r1',
          'phase': phase,
          'selected_plan': selectedPlan,
          'locked_plan': null,
          'confirmation_progress': {
            'mode': 'member_confirmation',
            'confirmed_member_ids': confirmedIds,
            'required_count': 4,
          },
        });
      }
      if (req.method == 'POST' && req.url.path.endsWith('/confirmations')) {
        if (!confirmedIds.contains('m01')) confirmedIds.add('m01');
        return _json({
          'room_id': 'r1',
          'phase': phase,
          'selected_plan': selectedPlan,
          'locked_plan': null,
          'confirmation_progress': {
            'mode': 'member_confirmation',
            'confirmed_member_ids': confirmedIds,
            'required_count': 4,
          },
          'accepted_new': true,
        });
      }
      return _json(
        _snapshotJson(
          phase: phase,
          myVote: myVote,
          selectedPlan: selectedPlan,
          confirmedIds: confirmedIds,
        ),
      );
    });

    await tester.pumpWidget(
      MaterialApp(
        home: OnlineRoomPage(store: store, httpClient: client),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byType(NavigationBar), findsOneWidget);

    // Switch to 候选 tab
    await tester.tap(find.text('候选'));
    await tester.pumpAndSettle();
    expect(find.text('广场与展览'), findsOneWidget);

    // Vote for c02
    await tester.tap(find.text('投一票').first);
    await tester.pumpAndSettle();
    expect(find.text('已投票'), findsOneWidget);

    // Organizer selects by majority
    await tester.tap(find.textContaining('按最高票定案'));
    await tester.pumpAndSettle();
    expect(find.text('确认 v1'), findsOneWidget);

    // Confirm v1
    await tester.ensureVisible(find.text('确认 v1'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('确认 v1'));
    await tester.pumpAndSettle();
    expect(find.textContaining('你已确认当前版本'), findsOneWidget);

    // Switch to 变更 tab and apply contingency
    await tester.tap(find.text('变更'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('场馆临时闭馆'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('预览').first);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('应用应急预案'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('应用应急预案'));
    await tester.pumpAndSettle();
    expect(find.text('复制变更通知发群'), findsOneWidget);

    // Switch to 协商 tab and post a message
    await tester.tap(find.text('协商'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).last, '大家看下备选方案');
    await tester.ensureVisible(find.text('发送'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('发送'));
    await tester.pumpAndSettle();
    expect(find.text('大家看下备选方案'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  group('v1.0 unlimited members & auto candidate regeneration', () {
    test('OnlineCandidateAutoEngine builds 4 proposals reacting to constraints and taboos', () {
      final list = OnlineCandidateAutoEngine.generateCandidates(
        tripDate: '2026-11-28',
        memberIds: ['m01', 'm02'],
        commonStart: DateTime.parse('2026-11-28T13:30:00+08:00'),
        commonEnd: DateTime.parse('2026-11-28T17:30:00+08:00'),
        commonTransports: ['metro', 'walk'],
        minBudgetCents: 10000,
        myInterests: ['摄影', '博物馆'],
        myTaboos: ['outdoor'],
        revision: 3,
      );
      expect(list, hasLength(4));
      expect(list.first['candidate_id'], 'auto-c01');
      expect(list.first['auto_revision'], 3);
      // Museum indoor route (auto-c01) has feasible status and includes all members in costs
      expect((list.first['rule_result'] as Map)['status'], 'feasible');
      expect((list.first['cost_per_member'] as Map).keys, ['m01', 'm02']);
      // Waterfront outdoor plaza route (auto-c02) is marked infeasible due to 'outdoor' taboo
      final c02 = list.firstWhere((e) => e['candidate_id'] == 'auto-c02');
      expect((c02['rule_result'] as Map)['status'], 'infeasible');
    });

    testWidgets('creates room in unlimited-member mode without altering strict create schema', (
      tester,
    ) async {
      SharedPreferences.setMockInitialValues({'room.server.v101': 'http://localhost:8000/api/v0.1'});
      await tester.binding.setSurfaceSize(const Size(390, 844));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final store = await SharedPreferencesRoomIdentityStore.create();

      Map<String, dynamic>? capturedCreateBody;
      final client = MockClient((req) async {
        if (req.method == 'POST' && req.url.path == '/api/v0.1/rooms') {
          capturedCreateBody = Map<String, dynamic>.from(
            jsonDecode(req.body) as Map,
          );
          return _json({
            'room_id': 'r-unlim',
            'invite_code': 'UNLIM8',
            'member': {
              'member_id': 'm01',
              'display_name': '测试房主',
              'role': 'organizer',
            },
            'member_token': 'tok-unlim',
          });
        }
        return _json({
          'room_id': 'r-unlim',
          'room_name': '周末不限人数',
          'trip_date': '2026-11-28',
          'timezone': 'Asia/Shanghai',
          'phase': 'collecting',
          'capacity': 4,
          'organizer_member_id': 'm01',
          'viewer_member_id': 'm01',
          'members': [
            {
              'member_id': 'm01',
              'display_name': '测试房主',
              'role': 'organizer',
              'submission_status': 'draft',
            },
          ],
          'submission_progress': {'submitted_count': 0, 'required_count': 4},
          'summary': null,
          'collection_round': 1,
          'preference_revision': 0,
        });
      });

      await tester.pumpWidget(
        MaterialApp(
          home: OnlineRoomPage(store: store, httpClient: client),
        ),
      );
      await tester.pumpAndSettle();

      // 不限人数 chip should exist and be selected by default
      final unlimitedChip = find.widgetWithText(ChoiceChip, '不限人数');
      expect(unlimitedChip, findsOneWidget);
      expect(tester.widget<ChoiceChip>(unlimitedChip).selected, isTrue);

      await tester.enterText(find.byType(TextField).at(0), '测试房主');
      await tester.enterText(find.byType(TextField).at(1), '周末不限人数');
      await tester.ensureVisible(find.text('创建房间'));
      await tester.tap(find.text('创建房间'));
      await tester.pumpAndSettle();

      // Remote API payload stays strictly 4 properties (no extra keys)
      expect(capturedCreateBody?.keys.toSet(), {
        'room_name',
        'display_name',
        'trip_date',
        'timezone',
      });
      expect(find.textContaining('不限人数（当前 1 人）'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('auto-regenerates candidates on local save AND remote preference_revision bump', (
      tester,
    ) async {
      SharedPreferences.setMockInitialValues({'room.server.v101': 'http://localhost:8000/api/v0.1'});
      await tester.binding.setSurfaceSize(const Size(390, 844));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final store = await SharedPreferencesRoomIdentityStore.create();
      await store.saveIdentity(
        RoomIdentity.fromResponse({
          'room_id': 'r-auto',
          'invite_code': 'AUTO01',
          'member': {
            'member_id': 'm01',
            'display_name': '甲',
            'role': 'organizer',
          },
          'member_token': 'tok-auto',
        }, tripDate: '2026-11-28'),
      );

      var rev = 1;
      final client = MockClient((req) async {
        if (req.method == 'PUT' && req.url.path.endsWith('/preferences/me')) {
          return _json({
            'room_id': 'r-auto',
            'member_id': 'm01',
            'submission_status': 'submitted',
            'submission_progress': {'submitted_count': 2, 'required_count': 4},
          });
        }
        return _json({
          'room_id': 'r-auto',
          'room_name': '自动重算测试',
          'trip_date': '2026-11-28',
          'timezone': 'Asia/Shanghai',
          'phase': 'collecting',
          'capacity': 4,
          'organizer_member_id': 'm01',
          'viewer_member_id': 'm01',
          'members': [
            {
              'member_id': 'm01',
              'display_name': '甲',
              'role': 'organizer',
              'submission_status': 'submitted',
            },
            {
              'member_id': 'm02',
              'display_name': '乙',
              'role': 'member',
              'submission_status': 'submitted',
            },
          ],
          'submission_progress': {'submitted_count': 2, 'required_count': 4},
          'summary': {
            'common_windows': [
              {
                'start': '2026-11-28T13:30:00+08:00',
                'end': '2026-11-28T17:30:00+08:00',
              },
            ],
            'common_allowed_transport': ['metro', 'walk'],
            'min_budget_cap': 10000,
          },
          'collection_round': 1,
          'preference_revision': rev,
        });
      });

      await tester.pumpWidget(
        MaterialApp(
          home: OnlineRoomPage(store: store, httpClient: client),
        ),
      );
      await tester.pumpAndSettle();

      // Local preference edit auto-generates 4 candidates
      await tester.ensureVisible(find.text('地铁').last);
      await tester.tap(find.text('地铁').last);
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('我明确没有地点禁忌'));
      await tester.tap(find.text('我明确没有地点禁忌'));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('保存修改并刷新'));
      await tester.tap(find.text('保存修改并刷新'));
      await tester.pumpAndSettle();
      expect(find.text('去评分与投票 (4)'), findsOneWidget);

      // Remote member modifies plan (preference_revision bumps 1 -> 2)
      rev = 2;
      await tester.ensureVisible(find.text('刷新快照'));
      await tester.tap(find.text('刷新快照'));
      await tester.pumpAndSettle();

      await tester.tap(find.text('候选'));
      await tester.pumpAndSettle();
      expect(find.textContaining('检测到成员修改了计划（修订 v2）'), findsOneWidget);
      expect(find.textContaining('省博人文与手作工坊'), findsOneWidget);

      // Voting & selection work seamlessly on auto-generated candidates
      await tester.tap(find.text('投一票').first);
      await tester.pumpAndSettle();
      expect(find.text('已投票'), findsOneWidget);
      await tester.tap(find.text('选定').first);
      await tester.pumpAndSettle();
      expect(find.textContaining('已选定'), findsWidgets);
      expect(tester.takeException(), isNull);
    });
  });
}

http.Response _json(Map<String, dynamic> body) => http.Response(
  jsonEncode(body),
  200,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Map<String, dynamic> _snapshotJson({
  required String phase,
  String? myVote,
  Map<String, dynamic>? selectedPlan,
  List<String> confirmedIds = const [],
}) => {
  'room_id': 'r1',
  'room_name': '周末联机出游',
  'trip_date': '2026-11-28',
  'timezone': 'Asia/Shanghai',
  'phase': phase,
  'capacity': 4,
  'organizer_member_id': 'm01',
  'viewer_member_id': 'm01',
  'members': [
    for (var i = 1; i <= 4; i++)
      {
        'member_id': 'm0$i',
        'display_name': ['甲', '乙', '丙', '丁'][i - 1],
        'role': i == 1 ? 'organizer' : 'member',
        'submission_status': 'submitted',
      },
  ],
  'submission_progress': {'submitted_count': 4, 'required_count': 4},
  'summary': {
    'common_windows': [
      {'start': '2026-11-28T13:30:00+08:00', 'end': '2026-11-28T17:30:00+08:00'},
    ],
    'common_allowed_transport': ['metro', 'walk'],
    'min_budget_cap': 8000,
  },
  'collection_round': 1,
  'preference_revision': 1,
  'candidate_batch': {
    'candidate_batch_id': 'b1',
    'preference_revision': 1,
    'input_hash': 'h1',
    'dataset_version': '1.2',
    'planner_version': '0.1',
    'feasible_count': 1,
    'summary_message': '已生成 1 条可行方案',
  },
  'voting': {
    'status': 'open',
    'voted_count': myVote == null ? 3 : 4,
    'required_count': 4,
    'counts': {'c02': myVote == null ? 3 : 4},
    'my_candidate_id': myVote,
    'recommended_candidate_id': 'c02',
  },
  'candidates': [
    {
      'candidate_id': 'c02',
      'display_name': '广场与展览',
      'window': {
        'start': '2026-11-28T13:30:00+08:00',
        'end': '2026-11-28T17:00:00+08:00',
      },
      'cost_per_member': {'m01': 6400, 'm02': 6400, 'm03': 6400, 'm04': 6400},
      'nodes': [
        {
          'node_id': 'c02-n01',
          'start': '2026-11-28T13:30:00+08:00',
          'end': '2026-11-28T14:00:00+08:00',
          'kind': 'transit',
          'transport': 'metro',
        },
        {
          'node_id': 'c02-n02',
          'start': '2026-11-28T14:00:00+08:00',
          'end': '2026-11-28T15:00:00+08:00',
          'kind': 'activity',
          'place_tag': 'plaza',
          'indoor': false,
        },
        {
          'node_id': 'c02-n03',
          'start': '2026-11-28T15:00:00+08:00',
          'end': '2026-11-28T16:30:00+08:00',
          'kind': 'activity',
          'place_tag': 'gallery',
          'indoor': true,
        },
      ],
      'rule_result': {'status': 'feasible'},
    },
  ],
  'selected_plan': selectedPlan,
  'locked_plan': null,
  'active_plan': null,
  'confirmation_progress': selectedPlan == null
      ? null
      : {
          'mode': 'member_confirmation',
          'confirmed_member_ids': confirmedIds,
          'required_count': 4,
        },
  'pending_change': null,
};
