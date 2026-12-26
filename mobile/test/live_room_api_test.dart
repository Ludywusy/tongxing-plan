// Opt-in cross-stack test. Starts a private local service and temporary database.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:tongxing_plan/online_room.dart';

const _repo = String.fromEnvironment('ROOM_REPO_ROOT');
const _python = String.fromEnvironment('ROOM_PYTHON');
const _publicBase = String.fromEnvironment('ROOM_PUBLIC_BASE');

void main() {
  test(
    'public HTTPS service supports a four-client journey with model drafts',
    () async {
      final base = RoomApiClient.normalizeBaseUrl(_publicBase);
      expect(Uri.parse(base).scheme, 'https');
      final transports = List.generate(4, (_) => http.Client());

      try {
        final clients = [
          for (final transport in transports)
            RoomApiClient(client: transport, baseUrl: base)
        ];
        for (final event in ['feasible', 'closure', 'delay']) {
          final nonce = DateTime.now().microsecondsSinceEpoch.toString();
          await _verifyExecution(
              clients,
              {
                'room_name': 'QA2-$nonce',
                'display_name': 'QA2-owner',
                'trip_date': '2026-12-05',
                'timezone': 'Asia/Shanghai',
              },
              () async {},
              publicNonce: nonce,
              event: event);
        }
      } finally {
        for (final transport in transports) {
          transport.close();
        }
      }
    },
    skip: _repo.isEmpty ||
        _publicBase.isEmpty ||
        !const bool.fromEnvironment('ROOM_PUBLIC_TEST'),
    timeout: const Timeout(Duration(minutes: 4)),
  );
  test(
    'four independent API clients agree before and after a real service restart',
    () async {
      final directory = await Directory.systemTemp.createTemp(
        'tongxing-room-live-',
      );
      final socket = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
      final port = socket.port;
      await socket.close();
      final client = http.Client();
      final transports = List.generate(4, (_) => http.Client());
      final base = 'http://127.0.0.1:$port/api/v0.1';
      Process? process;
      Future<void> stop() async {
        process?.kill();
        await process?.exitCode.timeout(const Duration(seconds: 10));
        process = null;
      }

      Future<void> start() async {
        process = await Process.start(
          _python,
          [
            '-m',
            'uvicorn',
            'backend.main:app',
            '--host',
            '127.0.0.1',
            '--port',
            '$port',
            '--log-level',
            'warning',
          ],
          workingDirectory: _repo,
          environment: {
            'PYTHONUTF8': '1',
            'TONGXING_EXTRACT_MODE': 'mock',
            'TONGXING_ROUTE_MODE': 'timeout',
            'TONGXING_ROOM_DB': '${directory.path}/rooms.sqlite3'
          },
        );
        process!.stdout.drain<void>();
        process!.stderr.drain<void>();
        for (var i = 0; i < 100; i++) {
          try {
            final response = await client
                .get(Uri.parse('http://127.0.0.1:$port/docs'))
                .timeout(const Duration(seconds: 1));
            if (response.statusCode == 200) return;
          } on Object {
            /* Service not ready yet. */
          }
          await Future<void>.delayed(const Duration(milliseconds: 100));
        }
        throw StateError('Local test service did not become ready');
      }

      try {
        await start();
        final apis = List.generate(
          4,
          (i) => RoomApiClient(client: transports[i], baseUrl: base),
        );
        final create = {
          'room_name': 'Synthetic API regression',
          'display_name': 'A',
          'trip_date': '2026-11-28',
          'timezone': 'Asia/Shanghai',
        };
        final room = await apis.first.createRoom(create, 'live-create');
        final members = <RoomIdentity>[RoomIdentity.fromResponse(room)];
        final joins = <Map<String, dynamic>>[];
        for (var i = 1; i < 4; i++) {
          final payload = {
            'invite_code': room['invite_code'],
            'display_name': 'client-$i',
          };
          joins.add(payload);
          final joined = await apis[i].joinRoom(payload, 'live-join-$i');
          expect(await apis[i].joinRoom(payload, 'live-join-$i'), joined);
          members.add(RoomIdentity.fromResponse(joined));
        }
        expect(members.map((m) => m.memberId).toSet(), hasLength(4));
        expect(members.map((m) => m.memberToken).toSet(), hasLength(4));
        expect(members.map((m) => m.roomId).toSet(), {members.first.roomId});
        await expectLater(
          apis.first.joinRoom({
            'invite_code': room['invite_code'],
            'display_name': 'fifth',
          }, 'live-fifth'),
          throwsA(
            isA<RoomApiException>().having((e) => e.code, 'code', 'ROOM_FULL'),
          ),
        );
        for (var i = 0; i < 4; i++) {
          final payload = _preferences(
            i.isEven ? 'bike' : 'bicycle',
            8000 + i * 100,
          );
          final saved = await apis[i].savePreferences(
            members[i].roomId,
            members[i].memberToken,
            payload,
          );
          expect(
            (saved['submission_progress'] as Map)['submitted_count'],
            i + 1,
          );
          final snapshot = await apis[(i + 1) % 4].getSnapshot(
            members.first.roomId,
            members[(i + 1) % 4].memberToken,
          );
          expect(snapshot.submittedCount, i + 1);
          if (i < 3) expect(snapshot.summary, isNull);
        }
        final repeat = await apis.first.savePreferences(
          members.first.roomId,
          members.first.memberToken,
          _preferences('bicycle', 8000),
        );
        expect((repeat['submission_progress'] as Map)['submitted_count'], 4);
        Future<List<Map<String, dynamic>>> snapshots() async {
          final values = <Map<String, dynamic>>[];
          for (var i = 0; i < 4; i++) {
            final value = await client.get(
              Uri.parse('$base/rooms/${members[i].roomId}'),
              headers: {'Authorization': 'Bearer ${members[i].memberToken}'},
            );
            final body = jsonDecode(value.body) as Map<String, dynamic>;
            expect(body.remove('viewer_member_id'), members[i].memberId);
            values.add(body);
          }
          return values;
        }

        final before = await snapshots();
        for (final snapshot in before) {
          expect(snapshot, before.first);
          expect((snapshot['summary'] as Map)['common_allowed_transport'], [
            'bicycle',
          ]);
          expect((snapshot['summary'] as Map)['min_budget_cap'], 8000);
        }
        await expectLater(
          apis.first.getSnapshot(members.first.roomId, 'invalid-test-token'),
          throwsA(
            isA<RoomApiException>().having((e) => e.statusCode, 'status', 401),
          ),
        );
        await expectLater(
          apis.first.savePreferences(
            members.first.roomId,
            members.first.memberToken,
            {..._preferences('bicycle', 8000), 'allowed_transport': []},
          ),
          throwsA(
            isA<RoomApiException>().having((e) => e.statusCode, 'status', 422),
          ),
        );
        await stop();
        await start();
        expect(await snapshots(), before);
        expect(await apis.first.createRoom(create, 'live-create'), room);
        for (var i = 1; i < 4; i++) {
          final replay = await apis[i].joinRoom(joins[i - 1], 'live-join-$i');
          expect(replay['member_token'], members[i].memberToken);
        }
        await _verifyExecution(apis, {...create, 'trip_date': '2026-12-05'},
            () async {
          await stop();
          await start();
        });
      } finally {
        for (final c in transports) {
          c.close();
        }
        await stop();
        client.close();
        await directory.delete(recursive: true);
      }
    },
    skip: _repo.isEmpty || _python.isEmpty,
    timeout: const Timeout(Duration(minutes: 2)),
  );
}

Map<String, dynamic> _preferences(String transport, int budget) => {
      'available_windows': [
        {'start': '2026-11-28T05:00:00Z', 'end': '2026-11-28T17:00:00+08:00'},
      ],
      'budget_cap': budget,
      'budget_basis': {
        'includes_transport': true,
        'scope': 'per_person',
        'share_rule': null,
      },
      'allowed_transport': [transport],
      'taboo_tags': [],
    };

Future<void> _verifyExecution(List<RoomApiClient> clients, JsonMap create,
    Future<void> Function() restart,
    {String? publicNonce, String event = 'feasible'}) async {
  final prefix = publicNonce ?? 'execution';
  JsonMap fixture(String path) =>
      jsonDecode(File('$_repo/$path').readAsStringSync());
  final change = fixture('fixtures/week6-change-cases.json');
  final forms = fixture('fixtures/week5-room-input.json')['members'];
  final scenario = change['cases'][event];
  final room = await clients.first.createRoom(create, '$prefix-room');
  final members = [
    RoomIdentity.fromResponse(room),
    for (var i = 1; i < 4; i++)
      RoomIdentity.fromResponse(await clients[i].joinRoom({
        'invite_code': room['invite_code'],
        'display_name': '旅伴$i',
      }, '$prefix-join-$i')),
  ];
  Future<RoomSnapshot> read(int i) =>
      clients[i].getSnapshot(members[i].roomId, members[i].memberToken);
  Future<JsonMap> post(int i, RoomOperation op, JsonMap body) =>
      clients[i].postRoom(members[i], op, body);
  final first = await read(0);
  final sample = fixture('schemas/preference-draft-cases.json')['cases'][0];
  final draft = PreferenceDraft.fromResponse(
      await post(0, RoomOperation.extract, {'text': sample['source_text']}),
      first);
  expect(draft.mock, publicNonce == null);
  expect(draft.values['budget_cap'], 8000);
  if (publicNonce != null && event == 'feasible') {
    final extra = await Future.wait([
      for (final phrase in [
        '13点30分到17点，每人预算53元含往返交通，可坐公交，地铁不行，无禁忌。',
        '明天下午一点到五点，预算77元，地铁、公交这三种均可。',
        '下午两点到五点，个人上限63元含往返交通，可坐地铁和公交，不去图书馆，喜欢美术馆。',
      ])
        post(0, RoomOperation.extract, {'text': phrase}),
    ]);
    final drafts = [
      for (final result in extra) PreferenceDraft.fromResponse(result, first)
    ];
    expect(drafts[0].values['budget_cap'], 5300);
    expect(drafts[0].values['allowed_transport'], ['bus']);
    expect(drafts[1].values, isNot(contains('allowed_transport')));
    expect(drafts[1].values, isNot(contains('budget_cap')));
    expect(drafts[1].questions.length, greaterThanOrEqualTo(3));
    expect(drafts[2].values['taboo_tags'], ['library']);
    expect(drafts[2].values['budget_cap'], 6300);
  }
  expect((await read(0)).submittedCount, 0);
  for (var i = 0; i < 4; i++) {
    final form = JsonMap.from(forms[i])
      ..remove('member_id')
      ..remove('display_name');
    form['interest_tags'] = [change['interests'][scenario['input']][i]];
    final sample = jsonDecode(
        File('assets/rehearsal.json').readAsStringSync())[members[i].memberId];
    if (scenario['input'] == 'demo') expect(sample, form);
    await clients[i]
        .savePreferences(members[i].roomId, members[i].memberToken, form);
  }
  final ready = await read(0);
  final owner = members.first;
  final api = clients.first;
  var published = await api.publishCandidates(owner.roomId, owner.memberToken,
      collectionRound: ready.collectionRound,
      preferenceRevision: ready.preferenceRevision);
  if (event == 'closure') {
    final reopened = await api.reopenRoom(owner.roomId, owner.memberToken,
        candidateBatchId: published.candidateBatch!.candidateBatchId);
    expect(reopened.collectionRound, ready.collectionRound + 1);
    expect((await read(2)).candidateBatch, isNull);
    published = await api.publishCandidates(owner.roomId, owner.memberToken,
        collectionRound: reopened.collectionRound,
        preferenceRevision: reopened.preferenceRevision);
  }
  final batchId = published.candidateBatch!.candidateBatchId;
  final id = scenario['candidate_id'];
  final other = published.candidates.firstWhere((c) =>
      c['candidate_id'] != id &&
      c['rule_result']['status'] == 'feasible')['candidate_id'];
  for (var i = 0; i < 4; i++) {
    final m = members[i];
    await clients[i].voteCandidate(m.roomId, m.memberToken,
        candidateBatchId: batchId, candidateId: i == 0 ? other : id);
  }
  final votes = await api.voteCandidate(owner.roomId, owner.memberToken,
      candidateBatchId: batchId, candidateId: id);
  expect(votes.voting!.counts[id], 4);
  await api.selectCandidate(owner.roomId, owner.memberToken,
      candidateBatchId: batchId, candidateId: other);
  final firstVersion = (await read(0)).selectedPlan!.version;
  await api.confirmPlan(owner.roomId, owner.memberToken,
      candidateId: other, version: firstVersion);
  await api.selectCandidate(owner.roomId, owner.memberToken,
      candidateBatchId: batchId,
      candidateId: id,
      expectedPlanVersion: firstVersion);
  final picked = await read(0);
  expect(picked.confirmationProgress!.confirmedMemberIds, isEmpty);
  final selected = picked.selectedPlan!;
  final ref = {'candidate_id': id, 'version': selected.version};
  for (var i = 0; i < 4; i++) {
    final m = members[i];
    await clients[i].confirmPlan(m.roomId, m.memberToken,
        candidateId: id, version: selected.version);
  }
  expect((await read(2)).lockedPlan!.version, selected.version);
  final calendar = {...ref, 'kind': 'calendar'};
  final old = await post(2, RoomOperation.previewExport, calendar);
  final state = RoomSnapshot.fromJson(await post(0, RoomOperation.start, ref));
  final leg = state.execution!.active['route']['timeline'][0];
  final quote = await post(1, RoomOperation.lookup, {
    'from_id': leg['from_id'],
    'to_id': leg['to_id'],
    'departure': leg['start'],
    'mode': leg['mode'],
    'dataset_version': leg['dataset_version'],
  });
  expect(quote['mode'],
      publicNonce == null ? 'offline_fallback' : 'offline_simulated');
  final request = {
    'base_version': selected.version,
    'event': scenario['request']['rain_event'] ?? scenario['request']['event']
  };
  Future<JsonMap> preview() async {
    final result = await post(0, RoomOperation.previewChange, request);
    final pending = (await read(1)).execution!.pending!;
    expect(pending, result['preview']);
    return {
      'base_version': pending['base_version'],
      'preview_id': pending['preview_id']
    };
  }

  if (event == 'delay') {
    final blocked = await post(0, RoomOperation.previewChange, {
      ...request,
      'event': change['cases']['infeasible']['request']['event']
    });
    expect(blocked['preview']['reason_code'], 'RETURN_AFTER_WINDOW');
    expect((await read(1)).execution!.pending, isNull);
  }
  final cancelled = await preview();
  await post(0, RoomOperation.cancelChange, cancelled);
  await expectLater(post(0, RoomOperation.applyChange, cancelled),
      _roomConflict('PREVIEW_INACTIVE'));
  final current = await preview();
  await post(0, RoomOperation.applyChange, current);
  await restart();
  for (var i = 0; i < 4; i++) {
    final result = (await read(i)).execution!;
    if (event == 'feasible') {
      expect(result.active['team_cost'], 4000);
      expect(result.active['display_name'], contains('图书馆'));
    } else if (event == 'closure') {
      expect(result.active['team_cost'], 8000);
      expect(result.active['route']['node_order'],
          isNot(contains('poi-library-east')));
    } else {
      expect(result.active['team_cost'], 1600);
      expect(result.active['window']['end'], contains('16:31'));
    }
    expect(result.organizerApproved, isTrue);
    expect(result.pending, isNull);
    expect(result.history, hasLength(2));
  }
  await expectLater(
      post(2, RoomOperation.confirmExport, {
        ...calendar,
        'preview_id': old['preview_id'],
        'confirmed': true,
      }),
      _roomConflict('STALE_PLAN_VERSION'));
  if (event != 'feasible') return;
  for (final kind in ['notification', 'calendar']) {
    final intent = {
      ...ref,
      'kind': kind,
      'version': (await read(3)).execution!.active['version']
    };
    final view = await post(3, RoomOperation.previewExport, intent);
    final result = await post(3, RoomOperation.confirmExport, {
      ...intent,
      'preview_id': view['preview_id'],
      'confirmed': true,
    });
    expect(result['content'], contains('图书馆'));
    expect(result['content'], isNot(contains('水车博览园')));
  }
}

Matcher _roomConflict(String code) => throwsA(
      isA<RoomApiException>()
          .having((exception) => exception.statusCode, 'status', 409)
          .having((exception) => exception.code, 'code', code),
    );
