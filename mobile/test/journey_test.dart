import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tongxing_plan/online_room.dart';

final JsonMap examples = jsonDecode(
  File('../fixtures/week6-change-previews.json').readAsStringSync(),
);
final JsonMap old = examples['before']['active_plan'];
final JsonMap preview = examples['feasible']['body']['preview'];
final JsonMap updated = {...old, ...preview['replacement'], 'version': 'v2'};

JsonMap room({
  String phase = 'executing',
  bool approved = false,
  String user = 'm01',
}) {
  final active = approved ? updated : old;
  final ref = {
    'candidate_id': old['candidate_id'],
    'version': active['version'],
  };
  return {
    'room_id': 'r-demo',
    'room_name': '兰州半日游',
    'trip_date': '2026-12-05',
    'timezone': 'Asia/Shanghai',
    'phase': phase,
    'capacity': 4,
    'viewer_member_id': user,
    'organizer_member_id': 'm01',
    'members': [
      for (int i = 1; i <= 4; i++)
        {
          'member_id': 'm0$i',
          'display_name': '成员$i',
          'role': i == 1 ? 'organizer' : 'member',
          'submission_status': 'submitted',
        },
    ],
    'submission_progress': {'submitted_count': 4, 'required_count': 4},
    'collection_round': 1,
    'preference_revision': 4,
    if (phase != 'collecting') ...{
      'candidate_batch': {
        'candidate_batch_id': 'b-demo',
        'feasible_count': 1,
        'dataset_version': 'lzu-poi-1.0.0',
        'planner_version': 'test',
      },
      'candidates': [
        {
          ...old,
          'rule_result': {
            'status': 'feasible',
            'reasons': [],
            'missing_fields': [],
          },
        },
      ],
      'selected_plan': ref,
      'locked_plan': ref,
      'confirmation_progress': examples[approved ? 'after' : 'before']
          ['confirmation_progress'],
      if (phase != 'confirming') 'active_plan': active,
      if (phase == 'change_pending') 'pending_change': preview,
      if (approved) 'change_history': examples['after']['change_history'],
    },
  };
}

http.Response reply(JsonMap json, [int status = 200]) => http.Response(
      jsonEncode(json),
      status,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );

Future<void> open(
  WidgetTester tester,
  JsonMap state,
  http.Response Function(String, JsonMap) send,
) async {
  await tester.binding.setSurfaceSize(const Size(390, 2100));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  SharedPreferences.setMockInitialValues(
      {'room.server.v101': 'http://localhost:8000/api/v0.1'});
  final store = await SharedPreferencesRoomIdentityStore.create();
  await store.saveIdentity(
    RoomIdentity.fromResponse({
      'room_id': 'r-demo',
      'member': (state['members'] as List).firstWhere(
        (m) => m['member_id'] == state['viewer_member_id'],
      ),
      'member_token': 'synthetic-only',
    }, tripDate: '2026-12-05'),
  );
  final client = MockClient((request) async {
    expect(request.headers['Authorization'], 'Bearer synthetic-only');
    if (request.method == 'GET') return reply(state);
    return send(
      request.url.path.split('/r-demo/').last,
      jsonDecode(request.body),
    );
  });
  await tester.pumpWidget(
    MaterialApp(home: OnlineRoomPage(store: store, httpClient: client)),
  );
  await tester.pumpAndSettle();
  if (state['phase'] != 'collecting') await tap(tester, '变更');
}

Future<void> tap(WidgetTester tester, String text) async {
  final f = find.text(text).first;
  await tester.ensureVisible(f);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
  expect(tester.takeException(), isNull);
}

// Replay the public schema cases inside the room response envelope. Only
// resolved fields can be copied to the editable form, never to the service.
JsonMap draftCase(String id) {
  final cases = jsonDecode(
    File('../schemas/preference-draft-cases.json').readAsStringSync(),
  )['cases'] as List;
  final item = cases.cast<JsonMap>().singleWhere((c) => c['case_id'] == id);
  final raw = item['draft'] as JsonMap;
  final fields = raw['fields'] as JsonMap;
  return {
    'schema_version': 'preference-draft-v1',
    'context': {
      'room_id': 'r-demo',
      'member_id': 'm01',
      'trip_date': '2026-12-05',
      'timezone': 'Asia/Shanghai',
      'collection_round': 1,
    },
    'fields': fields,
    'draft': {for (final f in fields.entries) f.key: f.value['value']},
    'issues': raw['issues'],
    'extraction': {'mode': 'mock'},
  };
}

Future<void> previewCase(WidgetTester t, String id) async {
  final data = draftCase(id);
  await open(t, room(phase: 'collecting'), (path, body) {
    expect(path, 'preferences/me/extract');
    return reply(data);
  });
  await tap(t, '用一句话填写偏好');
  await t.enterText(
    find.descendant(
        of: find.byType(AlertDialog), matching: find.byType(TextField)),
    '排练输入',
  );
  await tap(t, '生成草稿');
}

void main() {
  testWidgets('C03 locates the first end time and opens the return picker',
      (t) async {
    await previewCase(t, 'C03');
    final hint = find.textContaining('第 1 段结束时间');
    expect(hint, findsOneWidget);
    expect(find.textContaining('/fields/'), findsNothing);
    await tap(t, '使用草稿');
    expect(hint, findsOneWidget);
    expect(find.text('选择日期与时间'), findsNWidgets(2));
    expect(
        t.getTopLeft(hint).dy, greaterThan(t.getTopLeft(find.text('最晚返程')).dy));
    await t.ensureVisible(hint);
    await t.pumpAndSettle();
    await t.tap(hint);
    await t.pumpAndSettle();
    expect(t.widget<DatePickerDialog>(find.byType(DatePickerDialog)).helpText,
        '选择最晚返程日期');
  });

  testWidgets('C02 keeps the amount empty and places issues by their inputs',
      (t) async {
    await previewCase(t, 'C02');
    await tap(t, '使用草稿');
    final budget = find.byKey(const Key('online-budget'));
    final q = find.textContaining('这是您个人的上限吗');
    expect(t.widget<TextField>(budget).controller!.text, isEmpty);
    expect(t.getTopLeft(q).dy, greaterThan(t.getTopLeft(find.text('最晚返程')).dy));
    expect(t.getTopLeft(q).dy, lessThan(t.getTopLeft(budget).dy));
    expect(t.getTopLeft(find.textContaining('请重新勾选')).dy,
        greaterThan(t.getTopLeft(find.text('可接受的交通方式')).dy));
    expect(t.getTopLeft(find.textContaining('有没有不去')).dy,
        greaterThan(t.getTopLeft(find.text('不想去的地点')).dy));
    expect(t.takeException(), isNull);
  });

  testWidgets('C07 keeps cents, time and transport editable before submission',
      (t) async {
    await previewCase(t, 'C07');
    await tap(t, '使用草稿');
    final budget = find.byKey(const Key('online-budget'));
    expect(t.widget<TextField>(budget).controller!.text, '80');
    expect(find.textContaining('13:30'), findsWidgets);
    expect(find.textContaining('17:00'), findsWidgets);
    expect(t.widget<FilterChip>(find.widgetWithText(FilterChip, '地铁')).selected,
        isTrue);
    await t.enterText(budget, '79.99');
    expect(t.widget<TextField>(budget).controller!.text, '79.99');
  });

  test('draft pointers distinguish start and end and ignore malformed indexes',
      () {
    final snapshot = RoomSnapshot.fromJson(room(phase: 'collecting'));
    final data = draftCase('C03');
    data['issues'] = [
      for (final suffix in ['1/start', '0/end', '-1/end', '99/else'])
        {'field': '/fields/available_windows/value/$suffix', 'question': '核对时间'}
    ];
    final questions = PreferenceDraft.fromResponse(data, snapshot).questions;
    expect(questions.first, contains('第 2 段开始时间'));
    expect(questions[1], contains('第 1 段结束时间'));
    expect(questions.skip(2), everyElement(isNot(contains('第 '))));
    expect(questions, everyElement(contains('核对时间')));
  });
  testWidgets(
      'members can see event time, source and affected vs dependent nodes',
      (t) async {
    final state = room(phase: 'change_pending', user: 'm02');
    await open(t, state, (path, body) => throw StateError(path));
    expect(find.textContaining('模拟消息 · 12月5日 13:20 收到'), findsOneWidget);
    expect(find.textContaining('影响 13:50–15:00（北京时间）'), findsOneWidget);
    await tap(t, '对比变更前后');
    expect(find.text('直接影响'), findsOneWidget);
    expect(find.text('连带调整'), findsNWidgets(2));
    expect(find.text('保留'), findsNWidgets(2));
    expect(find.text('批准变更'), findsNothing);
  });

  testWidgets('a delay names its exact route segment on narrow screens',
      (t) async {
    final state = room(phase: 'change_pending', user: 'm02');
    final segment = old['route']['timeline'][0] as JsonMap;
    final code = segment['segment_id'];
    state['pending_change'] = {
      ...preview,
      'event': {
        'type': 'delay',
        'segment_id': code,
        'source': {'type': 'simulated', 'retrieved_at': '2026-12-05T05:20:00Z'},
        'window': {'start': segment['start'], 'end': segment['end']}
      },
      'reason': '$code 模拟延误 10 分钟。',
    };
    await open(t, state, (path, body) => throw StateError(path));
    await t.binding.setSurfaceSize(const Size(340, 860));
    await t.pumpAndSettle();
    expect(find.text('公交 · ${segment["display_name"]} 模拟延误 10 分钟。'),
        findsOneWidget);
    expect(find.textContaining('13:20 收到'), findsOneWidget);
    expect(find.textContaining('影响 13:30–13:55'), findsOneWidget);
    expect(t.takeException(), isNull);
    expect(find.text('批准变更'), findsNothing);
  });

  testWidgets(
      'history resolves the matching leg only, and tolerates missing timestamps',
      (t) async {
    final state = room(approved: true, user: 'm02');
    final leg = updated['route']['timeline'][2] as JsonMap;
    JsonMap row(String code) => {
          ...examples['after']['change_history'][0] as JsonMap,
          'event': {
            'type': 'delay',
            'segment_id': code,
            'source': {'type': 'simulated', 'retrieved_at': 'invalid'}
          },
          'reason': '$code 模拟延误 10 分钟。'
        };
    state['change_history'] = [row(leg['segment_id'] as String), row('absent')];
    await open(t, state, (path, body) => throw StateError(path));
    await tap(t, '变更记录（2）');
    expect(find.textContaining('公交 · ${leg["display_name"]} 模拟延误 10 分钟。'),
        findsOneWidget);
    expect(find.textContaining('所选路段 模拟延误 10 分钟。'), findsOneWidget);
    expect(find.textContaining('时间未提供'), findsNWidgets(2));
    expect(find.textContaining('absent'), findsNothing);
  });

  test('reject a draft returned for another member or round', () {
    final snapshot = RoomSnapshot.fromJson(room(phase: 'collecting'));
    for (final scope in [
      {'member_id': 'm04'},
      {'collection_round': 2},
    ]) {
      expect(
        () => PreferenceDraft.fromResponse({
          'schema_version': 'preference-draft-v1',
          'context': {
            'room_id': 'r-demo',
            'member_id': 'm01',
            'trip_date': '2026-12-05',
            'timezone': 'Asia/Shanghai',
            'collection_round': 1,
            ...scope,
          },
          'fields': {},
          'draft': {},
          'issues': [],
          'extraction': {'mode': 'mock'},
        }, snapshot),
        throwsFormatException,
      );
    }
  });

  testWidgets(
    'closure and delay use the selected IDs and cannot approve a rejected preview',
    (tester) async {
      final events = <JsonMap>[];
      await open(tester, room(), (path, body) {
        expect(path, 'changes/preview');
        events.add(body['event']);
        return reply({
          'preview': {'can_apply': false, 'reason': '当前时段没有受影响的活动。'},
        });
      });
      await tester.binding.setSurfaceSize(const Size(360, 740));
      await tester.pumpAndSettle();
      for (final kind in ['闭馆', '交通延误']) {
        await tap(tester, '模拟行程变更');
        await tap(tester, kind);
        await tap(tester, '预览变更');
        expect(find.text('保留原行程'), findsOneWidget);
        await tap(tester, '知道了');
        expect(find.text('批准变更'), findsNothing);
      }
      expect(events.first['place_id'], 'poi-waterwheel');
      expect(events.last['segment_id'], 't01a');
      expect(events.last['delay_minutes'], 10);
    },
  );

  test('reject a stale preview on a newer execution version', () {
    expect(
      () =>
          RoomSnapshot.fromJson(room(approved: true, phase: 'change_pending')),
      throwsFormatException,
    );
  });
  testWidgets(
    'use the actual v2, suppress 0/0 and pre-start writes, retain history',
    (tester) async {
      await open(
        tester,
        room(approved: true),
        (path, data) => throw StateError(path),
      );
      expect(
        tester.widget<Text>(find.byKey(const Key('current-route-title'))).data,
        updated['display_name'],
      );
      expect(find.text(old['display_name']), findsNothing);
      expect(find.text('发起人已批准变更'), findsOneWidget);
      expect(find.textContaining('0/0'), findsNothing);
      expect(find.text('返回收集偏好'), findsNothing);
      expect(find.text('改选方案'), findsNothing);
      expect(find.text('¥40'), findsOneWidget);
      expect(find.text('中山桥等候'), findsOneWidget);
      await tap(tester, '变更记录（2）');
      expect(find.textContaining('成员1、成员2、成员3、成员4'), findsWidgets);
    },
  );

  testWidgets(
    'pending changes leave current route active and members read only',
    (tester) async {
      await open(
        tester,
        room(phase: 'change_pending', user: 'm02'),
        (path, data) => throw StateError(path),
      );
      expect(
        tester.widget<Text>(find.byKey(const Key('current-route-title'))).data,
        old['display_name'],
      );
      expect(find.text(updated['display_name']), findsOneWidget);
      expect(find.text('¥80'), findsOneWidget);
      expect(find.text('批准变更'), findsNothing);
      expect(find.text('取消建议'), findsNothing);
      expect(find.text('开始行程'), findsNothing);
      expect(find.text('模拟行程变更'), findsNothing);
    },
  );

  testWidgets('start locked plan, preview, cancel then apply with fresh id', (
    tester,
  ) async {
    final state = room(phase: 'confirming');
    var count = 0;
    final ops = <String>[];
    await open(tester, state, (path, data) {
      ops.add(path);
      if (path == 'start') {
        expect(data, {'candidate_id': old['candidate_id'], 'version': 'v1'});
        state.addAll(room());
        return reply(state);
      }
      if (path == 'changes/preview') {
        count++;
        expect(data['event']['type'], 'rain');
        expect(data['event']['window']['start'], '2026-12-05T13:50:00+08:00');
        state.addAll(room(phase: 'change_pending'));
        state['pending_change'] = {...preview, 'preview_id': 'p$count'};
        return reply({'preview': state['pending_change']});
      }
      expect(data, {'preview_id': 'p$count', 'base_version': 'v1'});
      state.remove('pending_change');
      state.addAll(room(approved: path == 'changes/apply'));
      return reply({'room_id': 'r-demo'});
    });
    await tap(tester, '开始行程');
    await tap(tester, '确认开始');
    for (var i = 0; i < 2; i++) {
      await tap(tester, '模拟行程变更');
      await tap(tester, '预览变更');
      if (i == 0) await tap(tester, '取消建议');
    }
    await tap(tester, '批准变更');
    await tap(tester, '确认批准');
    expect(ops, [
      'start',
      'changes/preview',
      'changes/cancel',
      'changes/preview',
      'changes/apply',
    ]);
    expect(find.text('发起人已批准变更'), findsOneWidget);
  });

  testWidgets(
    'lookup uses directed segments and never overwrites the agreed cost',
    (tester) async {
      final segment = old['route']['timeline'][0] as JsonMap;
      var n = 0;
      await open(tester, room(), (path, data) {
        expect(path, 'routes/lookup');
        expect(data['from_id'], segment['from_id']);
        expect(data['to_id'], segment['to_id']);
        expect(data['departure'], segment['start']);
        return reply(
          ++n == 1
              ? {
                  'mode': 'offline_fallback',
                  'reason': 'timeout',
                  'segment': segment,
                }
              : {
                  'status': 'unavailable',
                  'segment': null,
                  'reason': 'no_coverage',
                },
        );
      });
      await tap(tester, '查询路段参考价');
      expect(find.textContaining('离线回退'), findsOneWidget);
      await tap(tester, '关闭');
      await tap(tester, '查询路段参考价');
      expect(find.textContaining('暂无覆盖'), findsOneWidget);
      await tap(tester, '关闭');
      expect(find.text('¥80'), findsOneWidget);
    },
  );

  testWidgets(
    'calendar and clipboard require a matching, separately confirmed preview',
    (tester) async {
      final writes = <String>[];
      final messenger = tester.binding.defaultBinaryMessenger;
      const channel = MethodChannel('tongxing/calendar');
      messenger.setMockMethodCallHandler(channel, (call) async {
        writes.add(call.arguments['content']);
        return true;
      });
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') {
          writes.add(call.arguments['text']);
        }
        return null;
      });
      addTearDown(() {
        messenger.setMockMethodCallHandler(channel, null);
        messenger.setMockMethodCallHandler(SystemChannels.platform, null);
      });
      var confirms = 0;
      var stale = false;
      await open(tester, room(approved: true), (path, data) {
        expect(data['version'], 'v2');
        final calendar = data['kind'] == 'calendar';
        final draft = <String, dynamic>{
          'candidate_id': updated['candidate_id'],
          'version': 'v2',
          'kind': data['kind'],
          'title': updated['display_name'],
          'timezone': 'Asia/Shanghai',
          'preview_id': 'demo',
          'meeting_point': '校门',
          'route_summary': '示意路线',
          ...updated['window'] as JsonMap,
        };
        if (path == 'exports/preview') return reply(draft);
        expect(path, 'exports/confirm');
        expect(data['confirmed'], isTrue);
        expect(data['preview_id'], 'demo');
        confirms++;
        if (stale) {
          return reply({
            'error': {'code': 'STALE_PLAN_VERSION', 'message': '旧版本'},
          }, 409);
        }
        return reply({
          ...draft,
          'media_type': calendar
              ? 'text/calendar; charset=utf-8'
              : 'text/plain; charset=utf-8',
          'content': calendar ? 'BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n' : '通知正文',
        });
      });
      for (final label in ['导出日历', '复制通知']) {
        await tap(tester, label);
        await tap(tester, '取消');
      }
      expect(writes, isEmpty);
      expect(confirms, 0);
      await tap(tester, '导出日历');
      await tap(tester, '保存 .ics');
      await tap(tester, '复制通知');
      await tap(tester, '确认复制');
      expect(writes, ['BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n', '通知正文']);
      stale = true;
      await tap(tester, '复制通知');
      await tap(tester, '确认复制');
      expect(confirms, 3);
      expect(writes, hasLength(2));
    },
  );

  testWidgets(
    'retry draft with original text, require unresolved answers and explicit submit',
    (tester) async {
      final ops = <String>[];
      await open(tester, room(phase: 'collecting'), (path, data) {
        ops.add(path);
        expect(data, {'text': '下午坐地铁'});
        if (ops.length == 1) {
          return reply({
            'error': {'code': 'EXTRACTION_UNAVAILABLE', 'message': '请重试'},
          }, 503);
        }
        return reply({
          'schema_version': 'preference-draft-v1',
          'context': {
            'room_id': 'r-demo',
            'member_id': 'm01',
            'trip_date': '2026-12-05',
            'timezone': 'Asia/Shanghai',
            'collection_round': 1,
          },
          'extraction': {'mode': 'mock'},
          'fields': {
            'allowed_transport': {'state': 'resolved'},
            'budget_cap': {'state': 'ambiguous'},
          },
          'draft': {
            'allowed_transport': ['metro'],
            'budget_cap': 5000,
          },
          'issues': [
            {'question': '请明确预算。'},
          ],
        });
      });
      await tap(tester, '用一句话填写偏好');
      await tester.enterText(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.byType(TextField),
        ),
        '下午坐地铁',
      );
      await tap(tester, '生成草稿');
      await tap(tester, '重试');
      await tap(tester, '使用草稿');
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('online-budget')))
            .controller!
            .text,
        isEmpty,
      );
      expect(
        tester
            .widget<FilterChip>(find.widgetWithText(FilterChip, '地铁'))
            .selected,
        isTrue,
      );
      expect(find.textContaining('请明确预算'), findsOneWidget);
      await tap(tester, '保存修改并刷新');
      expect(ops, ['preferences/me/extract', 'preferences/me/extract']);
    },
  );

  testWidgets(
      'a truncated HTTP 200 when starting never triggers a second write',
      (tester) async {
    final state = room(phase: 'confirming');
    var writes = 0;
    await open(tester, state, (path, body) {
      writes++;
      expect(path, 'start');
      state.addAll(room());
      return http.Response('{"phase":"executing"', 200);
    });
    await tap(tester, '开始行程');
    await tap(tester, '确认开始');
    expect(writes, 1);
    expect(find.text('模拟行程变更'), findsOneWidget);
    expect(find.text('开始行程'), findsNothing);
  });
  testWidgets('lost vote response is reconciled with the remote batch',
      (tester) async {
    final state = room(phase: 'confirming')
      ..remove('locked_plan')
      ..remove('selected_plan')
      ..remove('confirmation_progress')
      ..['phase'] = 'candidates'
      ..['voting'] = {
        'status': 'open',
        'required_count': 4,
        'voted_count': 0,
        'counts': {}
      };
    var writes = 0;
    await open(tester, state, (path, body) {
      writes++;
      expect(path, 'votes/me');
      state['voting']['my_candidate_id'] = body['candidate_id'];
      state['voting']['voted_count'] = 1;
      return http.Response('', 200);
    });
    await tap(tester, '候选');
    await tap(tester, '投一票');
    expect(writes, 1);
    expect(find.text('已投票'), findsOneWidget);
  });
}
