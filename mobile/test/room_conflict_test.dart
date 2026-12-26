import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tongxing_plan/app_theme.dart' show ScoreBadge;
import 'package:tongxing_plan/online_room.dart';
import 'package:tongxing_plan/plan_scoring.dart' show CandidateScore, PlanScoring;

Map<String, dynamic> _budget(String who, int actual, int cap) => {
      'rule_id': 'R-BUD-01',
      'member_ids': [who],
      'actual': actual,
      'threshold': cap,
      'message': '来自服务端的原始预算说明',
    };

Future<void> _open(
  WidgetTester tester, {
  Map<String, dynamic>? rule,
  int submitted = 4,
  bool organizer = true,
  bool localPreview = false,
  bool locked = false,
  bool emptyTransports = false,
  bool personalCoverage = false,
  String names = '甲乙丙丁',
  void Function(Map<String, dynamic>)? onSave,
}) async {
  await tester.binding.setSurfaceSize(const Size(390, 844));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  SharedPreferences.setMockInitialValues({
    'room.server.v101': 'http://localhost:8000/api/v0.1',
    if (submitted < 4 || localPreview)
      'room.settings.v1.synthetic-room':
          jsonEncode({'unlimited_members': true}),
  });
  final store = await SharedPreferencesRoomIdentityStore.create();
  final members = [
    for (var i = 1; i <= 4; i++)
      {
        'member_id': 'm0$i',
        'display_name': names[i - 1],
        'role': i == 1 ? 'organizer' : 'member',
        'submission_status': i <= submitted ? 'submitted' : 'pending',
      },
  ];
  await store.saveIdentity(RoomIdentity.fromResponse({
    'room_id': 'synthetic-room',
    'member': members[organizer ? 0 : 1],
    'member_token': 'test-only',
  }, tripDate: '2026-12-05'));

  Map<String, dynamic> coverage(String skipped) => {
        'group_score': .75,
        'members': {
          for (final member in members)
            member['member_id']!: {
              'matched_tags': member['member_id'] == skipped
                  ? <String>[]
                  : [member['member_id'] == 'm01' ? 'theme_park' : 'library'],
              'used_neutral_score': false,
            }
        },
      };
  final snapshot = {
    'room_id': 'synthetic-room',
    'room_name': '合成行程',
    'trip_date': '2026-12-05',
    'timezone': 'Asia/Shanghai',
    'phase':
        locked ? 'confirming' : (rule == null ? 'collecting' : 'candidates'),
    'capacity': 4,
    'viewer_member_id': organizer ? 'm01' : 'm02',
    'organizer_member_id': 'm01',
    'members': members,
    'submission_progress': {'submitted_count': submitted, 'required_count': 4},
    if (emptyTransports)
      'summary': {
        'common_windows': [
          {
            'start': '2026-12-05T13:30:00+08:00',
            'end': '2026-12-05T17:00:00+08:00'
          },
        ],
        'common_allowed_transport': <String>[],
        'min_budget_cap': 8000,
      },
    if (rule != null) ...{
      'candidate_batch': {
        'candidate_batch_id': 'test-batch',
        'feasible_count': 1
      },
      'candidates': [
        {
          'candidate_id': 'library',
          'display_name': '图书馆',
          if (personalCoverage) 'score': coverage('m01'),
          'rule_result': {'status': 'feasible'},
        },
        {
          'candidate_id': 'water',
          'display_name': '水车博览园 → 中山桥',
          if (personalCoverage) 'score': coverage('m02'),
          'rule_result': rule,
        },
      ],
      'voting': {
        'status': locked ? 'closed' : 'open',
        'counts': <String, int>{}
      },
      if (locked) ...{
        'selected_plan': {'candidate_id': 'water', 'version': 'v1'},
        'locked_plan': {'candidate_id': 'water', 'version': 'v1'},
        'confirmation_progress': {
          'mode': 'member_confirmation',
          'confirmed_member_ids': ['m01', 'm02', 'm03', 'm04'],
          'required_count': 4,
        }
      },
    },
  };
  final client = MockClient((request) async {
    Object body = snapshot;
    if (request.method == 'PUT') {
      onSave!(jsonDecode(utf8.decode(request.bodyBytes)));
      body = {
        'room_id': 'synthetic-room',
        'member_id': 'm01',
        'submission_status': 'submitted',
        'submission_progress': {
          'submitted_count': submitted,
          'required_count': 4
        },
      };
    } else {
      expect(request.method, 'GET');
    }
    return http.Response.bytes(utf8.encode(jsonEncode(body)), 200,
        headers: {'content-type': 'application/json; charset=utf-8'});
  });
  await tester.pumpWidget(
      MaterialApp(home: OnlineRoomPage(store: store, httpClient: client)));
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester t, String label) async {
  final item = find.text(label).last;
  await t.ensureVisible(item);
  await t.pumpAndSettle();
  await t.tap(item);
  await t.pumpAndSettle();
}

void main() {
  CandidateScore personal({
    Object? member,
    Map<String, int> costs = const {},
    List<String> interests = const ['landmark'],
    String? viewer = 'm01',
  }) {
    return PlanScoring.scoreOnlineCandidate(
      candidate: {
        'rule_result': {'status': 'feasible'},
        'nodes': [
          {'kind': 'activity', 'place_tag': 'landmark'},
        ],
        'score': {
          'group_score': .75,
          'members': {
            if (member != null) 'm01': member,
            'm02': {
              'matched_tags': ['library'],
            },
          },
        },
        'cost_per_member': costs,
      },
      viewerMemberId: viewer,
      myInterests: interests,
      myBudgetCents: 999,
      commonTransports: const {},
      memberCount: 2,
    );
  }

  test('a shared landmark covers outdoor via the viewer response', () {
    final score = personal(member: {
      'matched_tags': ['outdoor'],
      'used_neutral_score': false,
    }, interests: const ['outdoor']);
    expect(score.viewerInterestHit, isTrue);
    expect(score.matchedMembers, ['outdoor']);
    expect(score.similarityScore, 26);
  });

  test('neutral and explicit empty results do not adopt draft interests', () {
    final missing = personal(member: {'matched_tags': <String>[]});
    expect(missing.viewerInterestHit, isFalse);
    expect(missing.similarityScore, 16);
    final neutral = personal(member: {
      'matched_tags': <String>[],
      'used_neutral_score': true,
    });
    expect(neutral.viewerInterestHit, isNull);
    expect(neutral.similarityScore, 16);
  });

  test('missing or malformed viewer data never borrows another member', () {
    for (final member in [null, 4, {'matched_tags': [null]}]) {
      final score = personal(member: member, interests: const ['library']);
      expect(score.viewerInterestHit, isNull);
      expect(score.matchedMembers, isEmpty);
      expect(score.similarityScore, 16);
    }
  });

  test('score uses the current share including a one-cent split', () {
    const split = {'m01': 999, 'm02': 1000};
    final own = personal(costs: split);
    final other = personal(costs: split, viewer: 'm02');
    expect(own.conflictScore, 50);
    expect(own.similarityScore, 30);
    expect(other.conflictScore, 44);
    expect(other.similarityScore, 26);
    expect(personal(viewer: null, costs: split).conflictScore, 50);
  });

  for (final host in [true, false]) {
    testWidgets('shared order and own interest score for host=$host',
        (t) async {
      await _open(t,
          rule: {'status': 'feasible'},
          organizer: host,
          personalCoverage: true);
      await _tap(t, '候选');

      List<int> badges() => t
          .widgetList<ScoreBadge>(find.byType(ScoreBadge))
          .map((badge) => badge.score)
          .toList();

      expect(badges(), host ? [75, 85] : [85, 75]);
      expect(find.textContaining('服务端群体覆盖 75.0%'), findsNWidgets(2));
      expect(find.textContaining('个人兴趣已命中'), findsOneWidget);
      expect(find.textContaining('个人兴趣未命中'), findsOneWidget);
      expect(t.getTopLeft(find.text('图书馆')).dy,
          lessThan(t.getTopLeft(find.text('水车博览园 → 中山桥')).dy));

      await _tap(t, '共享顺序');
      await _tap(t, '我的匹配分优先');
      expect(badges(), [85, 75]);
      await _tap(t, '我的匹配');
      await _tap(t, '共享顺序');
      expect(badges(), host ? [75, 85] : [85, 75]);
      expect(t.takeException(), isNull);
    });
  }

  test('online local fallback recognizes exact activity tags', () {
    for (final interest in ['theme_park', 'library', 'landmark']) {
      final score = PlanScoring.scoreOnlineCandidate(
        candidate: {
          'rule_result': {'status': 'feasible'},
          'nodes': [
            {'kind': 'activity', 'place_tag': interest},
          ],
        },
        myInterests: [interest],
        myBudgetCents: null,
        commonTransports: const {},
        memberCount: 4,
      );
      expect(score.matchedMembers, [interest]);
      expect(score.similarityScore, 26);
    }
  });

  testWidgets(
      'mixed batch shows the same budget conflict in both tabs and blocks the water route',
      (t) async {
    await _open(t, rule: {
      'status': 'infeasible',
      'reasons': [_budget('m01', 2000, 300)],
    });
    const expected = '甲预计承担 20 元，个人上限 3 元，超出 17 元。';
    await _tap(t, '候选');
    expect(find.text(expected), findsOneWidget);
    expect(find.text('去协商'), findsOneWidget);
    expect(find.text('投一票'), findsOneWidget);
    await _tap(t, '去协商');
    expect(find.textContaining(expected), findsOneWidget);
    expect(find.textContaining('目前无硬冲突'), findsNothing);
    expect(t.takeException(), isNull);
  });

  testWidgets(
      'reasons preserve cents and individual caps, handle duplicates, and retain non-budget rules',
      (t) async {
    await _open(t, rule: {
      'status': 'infeasible',
      'reasons': [
        _budget('m01', 2050, 305),
        _budget('m01', 2050, 305),
        _budget('m02', 2050, 1200),
        {'rule_id': 'R-TRN-01', 'message': '成员不接受该交通方式'},
        null,
      ],
    });
    await _tap(t, '候选');
    expect(
        find.text('甲预计承担 20.50 元，个人上限 3.05 元，超出 17.45 元。\n'
            '乙预计承担 20.50 元，个人上限 12 元，超出 8.50 元。\n'
            '成员不接受该交通方式'),
        findsOneWidget);
  });

  for (final legacy in [true, false]) {
    testWidgets('infeasible with no detailed reason (legacy message $legacy)',
        (t) async {
      await _open(t, rule: {
        'status': 'infeasible',
        'reasons': [
          {'actual': null, 'threshold': 10},
          'ignored'
        ],
        if (legacy) 'message': '原有单条原因',
      });
      await _tap(t, '协商');
      expect(
          find.textContaining(legacy ? '原有单条原因' : '方案未通过约束检查'), findsOneWidget);
      expect(find.textContaining('目前无硬冲突'), findsNothing);
    });
  }

  testWidgets(
      'hand entry normalizes both activity names without dropping unknown tags',
      (t) async {
    Map<String, dynamic>? payload;
    await _open(t, onSave: (body) => payload = body);
    await t.enterText(find.byKey(const Key('online-budget')), '80');
    await _tap(t, '地铁');
    await _tap(t, '我明确没有地点禁忌');
    final field = find.byWidgetPredicate(
        (w) => w is TextField && w.decoration?.labelText == '感兴趣的活动（可选）');
    await t.ensureVisible(field);
    await t.enterText(field, '地标建筑、户外活动，地标,户外,其他兴趣');
    t.testTextInput.hide();
    await _tap(t, '保存修改并刷新');
    expect(payload?['interest_tags'], ['landmark', 'outdoor', '其他兴趣']);
    expect(payload?['must_visit_tags'], isEmpty);
  });

  testWidgets('incomplete fields take priority over any stale conflict',
      (t) async {
    await _open(t, rule: {
      'status': 'incomplete',
      'missing_fields': [
        {'member_id': 'm02', 'field': 'budget_basis'},
        {'member_id': null, 'field': 'window'},
      ],
      'reasons': [_budget('m02', 2000, 300)],
    });
    await _tap(t, '候选');
    expect(find.textContaining('请乙补全或核对预算口径'), findsOneWidget);
    expect(find.textContaining('请补全或核对行程时间'), findsOneWidget);
    expect(find.textContaining('超出 17 元'), findsNothing);
    expect(find.text('投一票'), findsOneWidget);
    await _tap(t, '协商');
    expect(find.textContaining('请乙补全或核对预算口径'), findsOneWidget);
  });

  testWidgets(
      'duplicate display names remain distinct; unknown IDs use the original message',
      (t) async {
    await _open(t, names: '甲甲丙丁', rule: {
      'status': 'infeasible',
      'reasons': [_budget('m02', 2010, 2000), _budget('invalid', 9000, 300)],
    });
    await _tap(t, '候选');
    expect(find.textContaining('甲（m02）预计承担 20.10 元，个人上限 20 元，超出 0.10 元。'),
        findsOneWidget);
    expect(find.textContaining('来自服务端的原始预算说明'), findsOneWidget);
    expect(find.textContaining('超出 87 元'), findsNothing);
  });

  testWidgets('a feasible result never shows a stale warning', (t) async {
    await _open(t, rule: {
      'status': 'feasible',
      'reasons': [_budget('m01', 2000, 300)],
    });
    await _tap(t, '候选');
    expect(find.text('投一票'), findsNWidgets(2));
    expect(find.text('去协商'), findsNothing);
    expect(find.textContaining('超出 17 元'), findsNothing);
  });

  for (final organizer in [true, false]) {
    final role = organizer ? 'organizer' : 'member';
    testWidgets('4/4 submissions show shared publication guidance for $role',
        (t) async {
      await _open(t, localPreview: true, organizer: organizer);
      await _tap(t, '候选');
      expect(find.textContaining('本机预演'), findsNothing);
      expect(find.textContaining('4/4 位成员已提交偏好'), findsOneWidget);
      expect(find.textContaining(organizer ? '全组可见' : '等待发起人'), findsOneWidget);
      expect(find.text('生成候选方案'), organizer ? findsOneWidget : findsNothing);
      expect(t.takeException(), isNull);
    });

    testWidgets('4/4 confirmations show the next step for $role', (t) async {
      await _open(t, organizer: organizer, locked: true, rule: {
        'status': 'feasible',
      });
      await _tap(t, '候选');
      expect(find.textContaining('等待其他成员'), findsNothing);
      expect(find.textContaining('全员已锁定 v1'), findsOneWidget);
      expect(find.textContaining(organizer ? '请到「变更」页开始行程' : '等待发起人开始行程'),
          findsOneWidget);
      expect(find.text('确认 v1'), findsNothing);
      await _tap(t, '前往行程与导出');
      expect(find.text('开始行程'), organizer ? findsOneWidget : findsNothing);
      expect(t.takeException(), isNull);
    });
  }

  testWidgets('unreported team transport is unknown during local preview',
      (t) async {
    await _open(t, submitted: 3);
    await _tap(t, '地铁');
    await _tap(t, '生成本机预演');
    await _tap(t, '候选');
    expect(find.textContaining('当前没有共同接受的交通方式'), findsNothing);
    expect(find.textContaining('全员约束满足'), findsNothing);
    expect(find.textContaining('3/4 位成员已提交偏好'), findsOneWidget);
    expect(find.textContaining('投票和选定仅在这台设备生效'), findsOneWidget);
    await _tap(t, '协商');
    expect(find.textContaining('尚未汇总全组偏好'), findsOneWidget);
    expect(find.textContaining('目前无硬冲突'), findsNothing);
    expect(t.takeException(), isNull);
  });

  testWidgets('reported empty transport intersection still blocks local routes',
      (t) async {
    await _open(t, submitted: 3, emptyTransports: true);
    await _tap(t, '地铁');
    await _tap(t, '生成本机预演');
    await _tap(t, '候选');
    expect(find.textContaining('当前没有共同接受的交通方式'), findsWidgets);
    expect(find.text('投一票'), findsNothing);
    await _tap(t, '协商');
    expect(find.textContaining('共同交通方式为空'), findsOneWidget);
    expect(t.takeException(), isNull);
  });

  testWidgets('a 3 of 4 preview cannot be mistaken for a shared publication',
      (t) async {
    await _open(t, submitted: 3);
    expect(find.text('生成候选方案'), findsNothing);
    expect(find.text('生成本机预演'), findsOneWidget);
    await _tap(t, '生成本机预演');
    expect(find.text('本机预演方案'), findsOneWidget);
    expect(find.text('房间候选方案'), findsNothing);
    expect(t.takeException(), isNull);
  });
}
