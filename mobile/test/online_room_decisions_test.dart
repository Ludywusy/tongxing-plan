import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tongxing_plan/online_room.dart';

void main() {
  testWidgets('organizer publishes, revotes, selects, confirms and reopens', (
    tester,
  ) async {
    final server = _DecisionServer();
    await _openRoom(tester, server, memberId: 'm01');

    await _tap(tester, find.text('发布候选'));
    expect(server.lastWrite, [
      'POST',
      'candidates/publish',
      {
        'collection_round': 1,
        'preference_revision': 4,
      }
    ]);
    expect(find.text('模拟路线一'), findsOneWidget);
    expect(find.text('r03 · 资料待补'), findsOneWidget);
    expect(find.byKey(const ValueKey('vote-r03')), findsNothing);
    expect(find.byKey(const ValueKey('select-r01')), findsNothing);

    await _tap(tester, find.text('模拟路线一'));
    expect(find.text('¥50'), findsWidgets);
    expect(find.text('校门 → 展馆 · 公交'), findsOneWidget);
    expect(find.text('四人固定测试数据'), findsOneWidget);

    await _tap(tester, find.byKey(const ValueKey('vote-r01')));
    expect(server.lastWrite, [
      'PUT',
      'votes/me',
      {
        'candidate_batch_id': 'batch-one',
        'candidate_id': 'r01',
      }
    ]);
    expect(find.text('4/4'), findsOneWidget);
    await _tap(tester, find.byKey(const ValueKey('vote-r02')));
    expect(find.text('已投此方案'), findsOneWidget);

    final readsBeforeSelection = server.reads;
    await _tap(tester, find.byKey(const ValueKey('select-r01')));
    expect(server.lastWrite, [
      'POST',
      'selection',
      {
        'candidate_batch_id': 'batch-one',
        'candidate_id': 'r01',
        'expected_plan_version': null,
      }
    ]);
    expect(server.reads, readsBeforeSelection + 1);
    expect(find.text('4/4 · 已冻结'), findsOneWidget);
    expect(find.text('0/4'), findsOneWidget);

    await _tap(tester, find.text('确认 v1'));
    expect(server.lastWrite, [
      'POST',
      'confirmations',
      {
        'candidate_id': 'r01',
        'version': 'v1',
      }
    ]);
    expect(find.text('已锁定'), findsOneWidget);
    expect(find.text('模拟路线一 · v1'), findsNWidgets(2));

    await _tap(tester, find.byKey(const ValueKey('select-r02')));
    expect(server.lastWrite, [
      'POST',
      'selection',
      {
        'candidate_batch_id': 'batch-one',
        'candidate_id': 'r02',
        'expected_plan_version': 'v1',
      }
    ]);
    expect(find.text('确认 v2'), findsOneWidget);
    expect(find.text('0/4'), findsOneWidget);
    expect(find.text('已锁定'), findsNothing);

    await _tap(tester, find.text('返回收集偏好'));
    await _tap(tester, find.text('返回收集'));
    expect(server.lastWrite, [
      'POST',
      'reopen',
      {
        'candidate_batch_id': 'batch-one',
      }
    ]);
    expect(find.text('发布候选'), findsOneWidget);
    expect(find.text('修改我的偏好'), findsOneWidget);
    expect(find.text('确认 v2'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'member reloads after stale confirmation and explicitly confirms current version',
      (
    tester,
  ) async {
    final server = _DecisionServer()
      ..published = true
      ..myVote = 'r01'
      ..selected = 'r01'
      ..version = 'v1';
    await _openRoom(tester, server, memberId: 'm02');
    expect(find.text('返回收集偏好'), findsNothing);
    expect(find.byKey(const ValueKey('select-r02')), findsNothing);
    expect(find.byKey(const ValueKey('vote-r02')), findsNothing);

    server
      ..selected = 'r02'
      ..version = 'v2';
    final readsBeforeConflict = server.reads;
    await _tap(tester, find.text('确认 v1'));
    expect(server.reads, readsBeforeConflict + 1);
    expect(server.lastWrite, [
      'POST',
      'confirmations',
      {
        'candidate_id': 'r01',
        'version': 'v1',
      }
    ]);
    expect(find.textContaining('已刷新房间'), findsWidgets);
    expect(find.text('确认 v2'), findsOneWidget);
    expect(find.text('0/4'), findsOneWidget);

    await _tap(tester, find.text('确认 v2'));
    expect(server.lastWrite, [
      'POST',
      'confirmations',
      {
        'candidate_id': 'r02',
        'version': 'v2',
      }
    ]);
    expect(find.text('已锁定'), findsOneWidget);
    expect(find.text('模拟路线二 · v2'), findsNWidgets(2));
    expect(tester.takeException(), isNull);
  });
}

Future<void> _openRoom(
  WidgetTester tester,
  _DecisionServer server, {
  required String memberId,
}) async {
  await tester.binding.setSurfaceSize(const Size(390, 1140));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  SharedPreferences.setMockInitialValues({});
  final store = await SharedPreferencesRoomIdentityStore.create();
  final client = MockClient(server.respond);
  addTearDown(client.close);
  await store.saveBaseUrl('http://10.0.0.2:8000/api/v0.1');
  await store.saveIdentity(RoomIdentity(
    roomId: 'room-one',
    memberId: memberId,
    displayName: memberId == 'm01' ? '甲' : '乙',
    role: memberId == 'm01' ? 'organizer' : 'member',
    memberToken: 'test-$memberId',
  ));
  await tester.pumpWidget(MaterialApp(
    home: OnlineRoomPage(store: store, httpClient: client),
  ));
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

class _DecisionServer {
  var reads = 0;
  var published = false;
  var round = 1;
  var locked = false;
  String? selected;
  String? version;
  String? myVote;
  List<Object?>? lastWrite;

  Future<http.Response> respond(http.Request request) async {
    final member = request.headers['Authorization']?.split('test-').last;
    expect(member, anyOf('m01', 'm02'));
    final path = request.url.path.replaceFirst('/api/v0.1/rooms/room-one', '');
    if (request.method == 'GET') {
      expect(path, isEmpty);
      reads++;
      return _response(_snapshot(member!));
    }

    final action = path.substring(1);
    final body = jsonDecode(request.body) as Map;
    lastWrite = [request.method, action, body];
    switch (action) {
      case 'candidates/publish':
        published = true;
      case 'votes/me':
        myVote = body['candidate_id'] as String;
      case 'selection':
        selected = body['candidate_id'] as String;
        version = version == null ? 'v1' : 'v2';
        locked = false;
        return _response({});
      case 'confirmations':
        if (body['version'] != version) {
          return _response({
            'error': {'code': 'STALE_PLAN_VERSION', 'message': '版本已更新'},
          }, 409);
        }
        locked = true;
        return _response({});
      case 'reopen':
        published = false;
        selected = null;
        version = null;
        myVote = null;
        locked = false;
        round++;
      default:
        fail('Unexpected request $request');
    }
    return _response(_snapshot(member!));
  }

  Map<String, dynamic> _snapshot(String viewer) => {
        'room_id': 'room-one',
        'room_name': '联调房间',
        'trip_date': '2026-12-05',
        'timezone': 'Asia/Shanghai',
        'phase': !published
            ? 'collecting'
            : selected == null
                ? 'candidates'
                : 'confirming',
        'capacity': 4,
        'organizer_member_id': 'm01',
        'viewer_member_id': viewer,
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
        'collection_round': round,
        'preference_revision': 4,
        if (published) ...{
          'candidate_batch': {
            'candidate_batch_id': 'batch-one',
            'dataset_version': 'mock-1',
            'planner_version': 'test-planner',
            'feasible_count': 2,
          },
          'voting': {
            'status': selected == null ? 'open' : 'frozen',
            'voted_count': myVote == null ? 3 : 4,
            'required_count': 4,
            'counts': {
              'r01': myVote == 'r01' ? 3 : 2,
              'r02': myVote == 'r02' ? 2 : 1
            },
            'my_candidate_id': myVote,
            'recommended_candidate_id': myVote == null ? null : 'r01',
          },
          'candidates': [
            _candidate('r01', '模拟路线一'),
            _candidate('r02', '模拟路线二'),
            {
              'candidate_id': 'r03',
              'display_name': '资料待补路线',
              'cost_per_member': {'m01': null},
              'rule_result': {
                'status': 'incomplete',
                'reasons': [],
                'missing_fields': [
                  {
                    'member_id': 'm01',
                    'field': 'budget_basis',
                    'rule_id': 'R-DATA-02'
                  },
                ],
              },
            },
          ],
        },
        if (selected != null) ...{
          'selected_plan': {'candidate_id': selected, 'version': version},
          'confirmation_progress': {
            'confirmed_member_ids': locked ? ['m01', 'm02', 'm03', 'm04'] : [],
            'required_count': 4,
          },
          if (locked)
            'locked_plan': {'candidate_id': selected, 'version': version},
        },
      };

  Map<String, dynamic> _candidate(String id, String label) => {
        'candidate_id': id,
        'display_name': label,
        'window': {
          'start': '2026-12-05T05:30:00Z',
          'end': '2026-12-05T09:00:00Z',
        },
        'cost_per_member': {'m01': 5000, 'm02': 5000, 'm03': 5000, 'm04': 5000},
        'team_cost': 20000,
        'nodes': [
          {'kind': 'transit', 'display_name': '校门 → 展馆', 'transport': 'bus'},
        ],
        'source': {'is_mock': true, 'note': '四人固定测试数据'},
        'rule_result': {
          'status': 'feasible',
          'reasons': [],
          'missing_fields': []
        },
      };
}

http.Response _response(Map<String, dynamic> json, [int status = 200]) =>
    http.Response(
      jsonEncode(json),
      status,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );
