import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tongxing_plan/main.dart' show fieldBuildVersion;
import 'package:tongxing_plan/online_room.dart';

const serverKey = 'room.server.v101';
const testServer = 'http://localhost:8023/api/v0.1';
const invite = 'TEST77';
const member = <String, dynamic>{
  'member_id': 'm01',
  'role': 'organizer',
  'display_name': '甲',
  'submission_status': 'draft',
};

Future<void> tap(WidgetTester t, String caption) async {
  final item = find.text(caption).last;
  await t.ensureVisible(item);
  await t.pumpAndSettle();
  await t.tap(item);
  await t.pumpAndSettle();
}

Future<SharedPreferences> openPage(WidgetTester t, List<String> requests,
    {bool storedAddress = false,
    bool storedIdentity = false,
    bool? enroll,
    bool failEnrollment = false}) async {
  await t.binding.setSurfaceSize(const Size(390, 844));
  addTearDown(() => t.binding.setSurfaceSize(null));
  SharedPreferences.setMockInitialValues(
      {if (storedAddress) serverKey: testServer});
  final store = await SharedPreferencesRoomIdentityStore.create();
  if (storedIdentity) {
    await store.saveIdentity(RoomIdentity.fromResponse({
      'room_id': 'field-room',
      'member': member,
      'invite_code': invite,
      'member_token': 'synthetic-for-test',
    }, tripDate: '2026-12-05'));
  }
  final client = MockClient((req) async {
    requests.add(req.method);
    expect(req.url.host, 'localhost');
    expect(req.url.port, 8023);
    final joiningMember = <String, dynamic>{
      ...member,
      'role': 'member',
      'member_id': 'm02',
      'display_name': '演练昵称'
    };
    if (req.method == 'POST' && enroll != null) {
      expect(req.url.path.endsWith('/rooms/join'), enroll);
      if (failEnrollment) throw http.ClientException('test connection lost');
      return http.Response.bytes(
          utf8.encode(jsonEncode({
            'room_id': 'field-room',
            'member': enroll ? joiningMember : member,
            if (!enroll) 'invite_code': invite,
            'member_token': 'synthetic-for-test',
          })),
          201,
          headers: {'content-type': 'application/json; charset=utf-8'});
    }
    expect(req.method, 'GET');
    final json = {
      'room_id': 'field-room',
      'room_name': '非公开房间名',
      'trip_date': '2026-12-05',
      'timezone': 'Asia/Shanghai',
      'phase': 'collecting',
      'capacity': 4,
      'organizer_member_id': 'm01',
      'viewer_member_id': enroll == true ? 'm02' : 'm01',
      'members': [member, if (enroll == true) joiningMember],
      'submission_progress': {'submitted_count': 0, 'required_count': 4},
    };
    return http.Response.bytes(utf8.encode(jsonEncode(json)), 200,
        headers: {'content-type': 'application/json; charset=utf-8'});
  });
  await t.pumpWidget(
      MaterialApp(home: OnlineRoomPage(store: store, httpClient: client)));
  await t.pumpAndSettle();
  return SharedPreferences.getInstance();
}

bool enabled(WidgetTester t, String label) {
  final f = find.ancestor(
      of: find.text(label),
      matching: find.byWidgetPredicate((w) => w is FilledButton));
  return t.widget<FilledButton>(f).onPressed != null;
}

void main() {
  for (final join in [true, false]) {
    testWidgets(
        'forget clears the visible ${join ? "join" : "create"} form and hidden fields',
        (t) async {
      final requests = <String>[];
      final prefs =
          await openPage(t, requests, storedAddress: true, enroll: join);
      Finder field(String label) => find.byWidgetPredicate(
          (w) => w is TextField && w.decoration?.labelText == label);
      Future<void> enter(String label, String text) async {
        await t.ensureVisible(field(label));
        await t.enterText(field(label), text);
        await t.pumpAndSettle();
      }

      await enter('你的显示名', '演练昵称');
      await enter('房间名称', '上组的标题');
      await tap(t, '我有邀请码');
      await enter('邀请码', invite);
      if (!join) await tap(t, '我要建房');
      await tap(t, join ? '输入邀请码加入' : '创建房间');
      expect(requests, ['POST', 'GET']);
      expect(prefs.getString('room.identity.v1'), isNotNull);
      await tap(t, '清除本机凭证');
      await tap(t, '清除本机凭证');
      if (find.text('新建共享房间').evaluate().isEmpty) await tap(t, '我要建房');
      expect(t.widget<TextField>(field('你的显示名')).controller!.text, isEmpty);
      expect(t.widget<TextField>(field('房间名称')).controller!.text, '兰州半日游');
      await tap(t, '我有邀请码');
      expect(t.widget<TextField>(field('邀请码')).controller!.text, isEmpty);
      expect(prefs.containsKey('room.identity.v1'), isFalse);
      expect(prefs.getString(serverKey), testServer);
      expect(requests, ['POST', 'GET']);
    });
  }

  testWidgets('forget removes only the active room data after confirmation',
      (t) async {
    final requests = <String>[];
    final prefs =
        await openPage(t, requests, storedAddress: true, storedIdentity: true);
    const activeKeys = [
      'room.preferences.v1.field-room.m01',
      'room.messages.v1.field-room',
      'room.contingency.v1.field-room',
      'room.settings.v1.field-room',
    ];
    for (final k in activeKeys) {
      await prefs.setString(k, 'local test');
    }
    await prefs.setString('room.messages.v1.another-room', 'other');
    await prefs.setString('room.preferences.v1.field-room.m02', 'other');
    await tap(t, '清除本机凭证');
    await tap(t, '取消');
    expect(prefs.containsKey('room.identity.v1'), isTrue);
    expect(activeKeys.every(prefs.containsKey), isTrue);
    await tap(t, '清除本机凭证');
    await tap(t, '清除本机凭证');
    expect(activeKeys.where(prefs.containsKey), isEmpty);
    expect(prefs.getString('room.messages.v1.another-room'), 'other');
    expect(prefs.getString('room.preferences.v1.field-room.m02'), 'other');
    expect(prefs.getString(serverKey), testServer);
    expect(requests, ['GET']);
  });

  testWidgets(
      'abandoning a failed join clears invitation and name without a post retry',
      (t) async {
    final requests = <String>[];
    final prefs = await openPage(t, requests,
        storedAddress: true, enroll: true, failEnrollment: true);
    await t.enterText(find.byType(TextField).first, '演练昵称');
    await tap(t, '我有邀请码');
    await t.enterText(find.byType(TextField).last, invite);
    await tap(t, '输入邀请码加入');
    expect(prefs.getString('room.pending-operation.v1'), isNotNull);
    await tap(t, '放弃重试并重新设置服务');
    await tap(t, '放弃请求');
    await tap(t, '我有邀请码');
    expect(find.text('演练昵称'), findsNothing);
    expect(find.text(invite), findsNothing);
    expect(prefs.containsKey('room.pending-operation.v1'), isFalse);
    expect(requests, ['POST']);
  });

  test('visible build number matches the package source of truth', () {
    final version = File('pubspec.yaml')
        .readAsLinesSync()
        .singleWhere((line) => line.startsWith('version: '));
    expect(version.substring('version: '.length).trim(), fieldBuildVersion);
  });

  testWidgets('no default host or enrollment before a service is chosen',
      (t) async {
    final requests = <String>[];
    final prefs = await openPage(t, requests);
    expect(enabled(t, '创建房间'), isFalse);
    await tap(t, '我有邀请码');
    expect(enabled(t, '输入邀请码加入'), isFalse);
    await tap(t, '设置本场服务');
    await t.enterText(find.byType(TextFormField), 'http://localhost:8023');
    await tap(t, '取消');
    expect(prefs.containsKey(serverKey), isFalse);
    expect(enabled(t, '输入邀请码加入'), isFalse);
    expect(requests, isEmpty);
  });

  testWidgets(
      'address requires explicit save and can be removed before joining',
      (t) async {
    final requests = <String>[];
    final prefs = await openPage(t, requests);
    await tap(t, '设置本场服务');
    await t.enterText(
        find.byType(TextFormField), 'http://localhost:8023?invite=invalid');
    await tap(t, '保存');
    expect(prefs.containsKey(serverKey), isFalse);
    expect(find.text('房间服务设置'), findsOneWidget);
    await t.enterText(find.byType(TextFormField), 'http://localhost:8023/');
    await tap(t, '保存');
    expect(prefs.getString(serverKey), testServer);
    expect(enabled(t, '创建房间'), isTrue);
    await t.tap(find.byTooltip('房间服务设置'));
    await t.pumpAndSettle();
    await tap(t, '清除地址');
    expect(prefs.containsKey(serverKey), isFalse);
    expect(enabled(t, '创建房间'), isFalse);
    expect(requests, isEmpty);
  });

  testWidgets(
      'restoring an identity with no matching server never sends a request',
      (t) async {
    final requests = <String>[];
    await openPage(t, requests, storedIdentity: true);
    expect(find.textContaining('原服务地址缺失'), findsWidgets);
    expect(find.byTooltip('房间服务设置'), findsNothing);
    for (final state in [
      AppLifecycleState.inactive,
      AppLifecycleState.hidden,
      AppLifecycleState.paused,
      AppLifecycleState.hidden,
      AppLifecycleState.inactive,
      AppLifecycleState.resumed,
    ]) {
      t.binding.handleAppLifecycleStateChanged(state);
      await t.pump();
    }
    await t.pumpAndSettle();
    expect(requests, isEmpty);
  });

  testWidgets('invite text omits room details, credentials and service address',
      (t) async {
    final requests = <String>[];
    String? copied;
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') copied = call.arguments['text'];
      return null;
    });
    addTearDown(() =>
        messenger.setMockMethodCallHandler(SystemChannels.platform, null));
    await openPage(t, requests, storedIdentity: true, storedAddress: true);
    expect(requests, ['GET']);
    expect(copied, isNull);
    expect(
        t
            .widget<TextField>(find.byKey(const Key('online-budget')))
            .controller!
            .text,
        isEmpty);
    expect(find.textContaining('13:30'), findsWidgets);
    expect(find.textContaining('17:00'), findsWidgets);
    await tap(t, '分享文案');
    expect(copied, contains(invite));
    for (final item in [
      'localhost',
      '8023',
      'api/v0.1',
      'synthetic-for-test',
      'field-room',
      '非公开房间名'
    ]) {
      expect(copied, isNot(contains(item)));
    }
  });
}
