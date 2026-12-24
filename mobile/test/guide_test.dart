import 'dart:io';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tongxing_plan/app_theme.dart';
import 'package:tongxing_plan/place_guide.dart';
import 'package:tongxing_plan/online_room.dart';
import 'journey_test.dart' as fixture;

void main() {
  test('bundled guide exactly matches team sources and direction IDs', () {
    for (final key in ['poi', 'travel_times', 'sources']) {
      expect(jsonDecode(File('assets/$key.json').readAsStringSync()),
          jsonDecode(File('../data/$key.json').readAsStringSync()));
    }
    final docs = jsonDecode(File('assets/poi.json').readAsStringSync());
    final places = [docs['origin'], ...docs['pois']];
    final ids = places.map((p) => p['id']).toSet();
    expect(ids, hasLength(13));
    final legs = jsonDecode(
        File('assets/travel_times.json').readAsStringSync())['segments'];
    expect(legs, hasLength(34));
    for (final leg in legs) {
      expect(ids, contains(leg['from_id']));
      expect(ids, contains(leg['to_id']));
      expect(leg['demonstration']['fare_cents'], isA<int>());
    }
  });
  testWidgets('offline place search shows both travel directions and units',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(360, 780));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.runAsync(() async {
      await tester.pumpWidget(
          MaterialApp(theme: buildAppTheme(), home: const PlaceGuide()));
      await Future<void>.delayed(const Duration(milliseconds: 200));
    });
    await tester.pumpAndSettle();
    expect(find.textContaining('34 条单向路段'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '水车');
    await tester.pumpAndSettle();
    await tester.tap(find.text('水车博览园'));
    await tester.pumpAndSettle();
    expect(find.textContaining('正门 → 水车博览园'), findsOneWidget);
    expect(find.textContaining('水车博览园 → 兰州大学'), findsOneWidget);
    expect(find.textContaining('¥2.00/人'), findsWidgets);
    expect(tester.takeException(), isNull);
  });
  test('transport with unclear evidence is never silently accepted', () {
    final snapshot = RoomSnapshot.fromJson(fixture.room(phase: 'collecting'));
    final draft = PreferenceDraft.fromResponse({
      'context': {
        'room_id': snapshot.roomId,
        'member_id': snapshot.viewerMemberId,
        'timezone': snapshot.timezone,
        'collection_round': snapshot.collectionRound,
        'trip_date': snapshot.tripDate
      },
      'schema_version': 'preference-draft-v1',
      'fields': {
        'allowed_transport': {'state': 'ambiguous'}
      },
      'draft': {
        'allowed_transport': ['bus', 'metro']
      },
      'extraction': {'mode': 'mock'},
      'issues': [
        {
          'field': '/fields/allowed_transport',
          'question': '请确认',
          'evidence': '我不坐地铁',
          'options': ['bus', 'metro']
        }
      ]
    }, snapshot);
    expect(draft.values.containsKey('allowed_transport'), isFalse);
    expect(draft.questions.single, contains('我不坐地铁'));
    expect(draft.questions.single, contains('公交、地铁'));
  });

  testWidgets('rehearsal fills only this member and waits for explicit consent',
      (tester) async {
    var writes = 0;
    final state = fixture.room(phase: 'collecting', user: 'm03');
    await fixture.open(tester, state, (path, data) {
      writes++;
      expect(path, 'preferences/me');
      expect(data['budget_cap'], 10000);
      expect(data['allowed_transport'], ['metro', 'bus', 'walk']);
      expect(data['interest_tags'], ['outdoor']);
      expect(
          data['available_windows'][0]['start'], '2026-12-05T13:30:00+08:00');
      return fixture.reply({'submission_status': 'submitted'});
    });
    await fixture.tap(tester, '填入我的降雨演练样例');
    await tester.runAsync(() async {
      await Future<void>.delayed(const Duration(milliseconds: 150));
    });
    await tester.pumpAndSettle();
    await fixture.tap(tester, '填入样例');
    expect(writes, 0);
    await fixture.tap(tester, '保存修改并刷新');
    expect(writes, 1);
  });
}
