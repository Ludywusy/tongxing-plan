// Opt-in cross-stack test. Starts a private local service and temporary database.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:tongxing_plan/online_room.dart';

const _repo = String.fromEnvironment('ROOM_REPO_ROOT');
const _python = String.fromEnvironment('ROOM_PYTHON');

void main() {
  test(
    'four clients publish, vote, confirm and recover a locked plan after restart',
    () async {
      final directory = await Directory.systemTemp.createTemp(
        'tongxing-room-live-',
      );
      final socket = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
      final port = socket.port;
      await socket.close();
      final client = http.Client();
      final memberClients = List.generate(4, (_) => http.Client());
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
          environment: {'TONGXING_ROOM_DB': '${directory.path}/rooms.sqlite3'},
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
          (i) => RoomApiClient(client: memberClients[i], baseUrl: base),
        );
        final create = {
          'room_name': 'Synthetic API regression',
          'display_name': 'A',
          'trip_date': '2026-12-05',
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
            'metro',
            'bus',
            'taxi',
            'walk',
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
        final locked = await _verifyDecisions(apis, members);
        final beforeRestart = await snapshots();
        await stop();
        await start();
        expect(await snapshots(), beforeRestart);
        for (var i = 0; i < 4; i++) {
          final member = members[i];
          final restored = await apis[i].getSnapshot(
            member.roomId,
            member.memberToken,
          );
          expect(restored.decision!.locked!.candidateId, locked.candidateId);
          expect(restored.decision!.locked!.version, locked.version);
          expect(restored.decision!.voting!.mine, locked.candidateId);
          expect(restored.decision!.confirmed,
              members.map((m) => m.memberId).toSet());
        }
        expect(await apis.first.createRoom(create, 'live-create'), room);
        for (var i = 1; i < 4; i++) {
          final replay = await apis[i].joinRoom(joins[i - 1], 'live-join-$i');
          expect(replay['member_token'], members[i].memberToken);
        }
      } finally {
        await stop();
        client.close();
        for (final memberClient in memberClients) {
          memberClient.close();
        }
        await directory.delete(recursive: true);
      }
    },
    skip: _repo.isEmpty || _python.isEmpty,
    timeout: const Timeout(Duration(minutes: 2)),
  );
}

Future<RoomPlan> _verifyDecisions(
  List<RoomApiClient> apis,
  List<RoomIdentity> members,
) async {
  Future<RoomSnapshot> read(int i) =>
      apis[i].getSnapshot(members[i].roomId, members[i].memberToken);

  Future<RoomDecision> send(
    int i,
    RoomDecisionAction action,
    Map<String, dynamic> payload,
  ) async =>
      (await apis[i].writeDecision(members[i], action, payload)).decision!;

  Map<String, dynamic> publishInput(RoomDecision decision) => {
        'collection_round': decision.collectionRound,
        'preference_revision': decision.preferenceRevision,
      };

  Map<String, dynamic> voteInput(String batchId, String candidateId) => {
        'candidate_batch_id': batchId,
        'candidate_id': candidateId,
      };

  Map<String, dynamic> confirmInput(RoomPlan plan) => {
        'candidate_id': plan.candidateId,
        'version': plan.version,
      };

  final initial = (await read(0)).decision!;
  final firstPublish = publishInput(initial);
  final published = await send(0, RoomDecisionAction.publish, firstPublish);
  final firstBatch = published.batch!;
  expect(firstBatch.plannerVersion, startsWith('planner-baseline-'));
  expect(firstBatch.datasetVersion, 'lzu-poi-1.0.0');
  final feasible =
      published.candidates.where((c) => c.status == 'feasible').toList();
  expect(feasible, hasLength(firstBatch.feasibleCount));
  expect(feasible.length, greaterThanOrEqualTo(2));
  final first = feasible[0];
  final second = feasible[1];
  expect(first.source['is_mock'], true);
  expect(first.title, matches(RegExp(r'[\u4E00-\u9FFF]')));
  expect(first.costs.keys.toSet(), members.map((m) => m.memberId).toSet());
  expect(first.costs.values.fold<int>(0, (total, cost) => total + cost!),
      first.teamCost);
  expect(first.score!['group_score'], isA<num>());
  for (var i = 1; i < 4; i++) {
    final decision = (await read(i)).decision!;
    expect(decision.batch!.id, firstBatch.id);
    expect(decision.candidates.map((candidate) => candidate.id),
        published.candidates.map((candidate) => candidate.id));
  }
  final firstVote = voteInput(firstBatch.id, first.id);
  final secondVote = voteInput(firstBatch.id, second.id);
  final firstSelection = {...firstVote, 'expected_plan_version': null};
  await expectLater(
    send(0, RoomDecisionAction.select, firstSelection),
    _roomConflict('VOTES_PENDING'),
  );
  for (var i = 0; i < 4; i++) {
    final vote =
        await send(i, RoomDecisionAction.vote, i < 2 ? firstVote : secondVote);
    expect(vote.voting!.votedCount, i + 1);
    expect(vote.voting!.mine, i < 2 ? first.id : second.id);
  }
  final repeatedVote = await send(0, RoomDecisionAction.vote, firstVote);
  expect(repeatedVote.voting!.votedCount, 4);
  expect(repeatedVote.voting!.counts[first.id], 2);
  final changedVote = await send(0, RoomDecisionAction.vote, secondVote);
  expect(changedVote.voting!.votedCount, 4);
  expect(changedVote.voting!.counts[first.id], 1);
  expect(changedVote.voting!.counts[second.id], 3);
  expect(changedVote.voting!.recommended, second.id);

  final selected = await send(0, RoomDecisionAction.select, firstSelection);
  final firstPlan = selected.selected!;
  expect(firstPlan.candidateId, first.id);
  expect(selected.voting!.status, 'frozen');
  final confirmed =
      await send(0, RoomDecisionAction.confirm, confirmInput(firstPlan));
  expect(confirmed.confirmed, {members[0].memberId});
  final repeated =
      await send(0, RoomDecisionAction.confirm, confirmInput(firstPlan));
  expect(repeated.confirmed, confirmed.confirmed);
  expect(repeated.locked, isNull);

  final reselected = await send(0, RoomDecisionAction.select, {
    ...secondVote,
    'expected_plan_version': firstPlan.version,
  });
  final secondPlan = reselected.selected!;
  expect(secondPlan.candidateId, second.id);
  expect(secondPlan.version, isNot(firstPlan.version));
  expect(reselected.confirmed, isEmpty);
  await expectLater(
    send(1, RoomDecisionAction.confirm, confirmInput(firstPlan)),
    _roomConflict('STALE_PLAN_VERSION'),
  );
  final reopened = await send(0, RoomDecisionAction.reopen, {
    'candidate_batch_id': firstBatch.id,
  });
  expect(reopened.collectionRound, published.collectionRound + 1);
  expect(reopened.preferenceRevision, published.preferenceRevision);
  expect(reopened.batch, isNull);
  expect(reopened.selected, isNull);
  await apis[1].savePreferences(
    members[1].roomId,
    members[1].memberToken,
    _preferences('bicycle', 8400),
  );
  await expectLater(
    send(0, RoomDecisionAction.publish, firstPublish),
    _roomConflict('STALE_PLANNING_INPUT'),
  );
  final updated = (await read(0)).decision!;
  expect(updated.preferenceRevision, initial.preferenceRevision + 1);
  final republished =
      await send(0, RoomDecisionAction.publish, publishInput(updated));
  final secondBatch = republished.batch!;
  expect(secondBatch.id, isNot(firstBatch.id));
  expect(republished.voting!.votedCount, 0);
  await expectLater(
    send(0, RoomDecisionAction.vote, firstVote),
    _roomConflict('STALE_CANDIDATE_BATCH'),
  );
  final newCandidate = republished.candidates
      .firstWhere((candidate) => candidate.status == 'feasible');
  final newVote = voteInput(secondBatch.id, newCandidate.id);
  for (var i = 0; i < 4; i++) {
    await send(i, RoomDecisionAction.vote, newVote);
  }
  final finalSelection = await send(0, RoomDecisionAction.select, {
    ...newVote,
    'expected_plan_version': null,
  });
  final finalPlan = finalSelection.selected!;
  expect(finalPlan.version, isNot(secondPlan.version));
  await expectLater(
    send(2, RoomDecisionAction.confirm, confirmInput(secondPlan)),
    _roomConflict('STALE_PLAN_VERSION'),
  );
  for (var i = 0; i < 4; i++) {
    final progress =
        await send(i, RoomDecisionAction.confirm, confirmInput(finalPlan));
    expect(progress.confirmed.length, i + 1);
    expect(progress.requiredConfirmations, 4);
    if (i < 3) {
      expect(progress.locked, isNull);
    } else {
      expect(progress.locked!.candidateId, finalPlan.candidateId);
      expect(progress.locked!.version, finalPlan.version);
    }
  }
  return finalPlan;
}

Matcher _roomConflict(String code) => throwsA(
      isA<RoomApiException>()
          .having((exception) => exception.statusCode, 'status', 409)
          .having((exception) => exception.code, 'code', code),
    );

Map<String, dynamic> _preferences(String transport, int budget) => {
      'available_windows': [
        {'start': '2026-12-05T05:30:00Z', 'end': '2026-12-05T17:00:00+08:00'},
      ],
      'budget_cap': budget,
      'budget_basis': {
        'includes_transport': true,
        'scope': 'per_person',
        'share_rule': null,
      },
      'allowed_transport': [transport, 'metro', 'bus', 'taxi', 'walk'],
      'taboo_tags': [],
    };
