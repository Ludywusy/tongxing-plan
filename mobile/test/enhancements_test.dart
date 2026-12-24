import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tongxing_plan/main.dart';
import 'package:tongxing_plan/room_time.dart';
import 'package:tongxing_plan/trip_session.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('TripSession v0.4 enhancements', () {
    test('computes live group intersection, recommendation, and reset', () async {
      final session = await TripSession.fromAsset();

      expect(session.hasCommonWindow, isTrue);
      expect(session.commonWindowLabel, '13:30–17:00');
      expect(session.commonTransports, containsAll(['metro', 'walk']));
      expect(session.minimumBudgetCap, 8000);
      expect(session.feasibleCandidateCount, 2);
      expect(session.recommendedCandidateId, 'c02');

      session.updateWindow(
        'm01',
        startAt: RoomTime.fromWallTime(DateTime.utc(2026, 11, 21, 17, 15)),
        endAt: RoomTime.fromWallTime(DateTime.utc(2026, 11, 21, 18, 0)),
      );
      expect(session.hasCommonWindow, isFalse);
      expect(session.commonWindowLabel, '暂无交集');

      session.resetSession();
      expect(session.hasCommonWindow, isTrue);
      expect(session.commonWindowLabel, '13:30–17:00');
    });

    test('supports custom proposal, batch submit/confirm, check-in, and checklist', () async {
      final session = await TripSession.fromAsset();
      final baseStart = RoomTime.fromWallTime(DateTime.utc(2026, 11, 21, 13, 45));
      final baseEnd = RoomTime.fromWallTime(DateTime.utc(2026, 11, 21, 16, 45));

      expect(
        session.addCustomCandidate(
          name: '',
          start: baseStart,
          end: baseEnd,
          transport: 'metro',
          costYuan: 50,
          placeTags: ['gallery'],
          indoor: true,
        ),
        isFalse,
      );

      expect(
        session.addCustomCandidate(
          name: '省博观展',
          start: baseStart,
          end: baseEnd,
          transport: 'metro',
          costYuan: 50,
          placeTags: ['museum'],
          indoor: true,
        ),
        isTrue,
      );
      expect(session.candidates.length, 4);
      final custom = session.candidates.last;
      expect(session.checkCandidate(custom).status, CandidateStatus.feasible);
      expect(session.isAllIndoor(custom), isTrue);

      expect(session.submitAllPending(), 4);
      expect(session.allSubmitted, isTrue);

      session.setActiveMember('m01');
      expect(session.selectCandidate(custom['candidate_id'] as String), isTrue);
      expect(session.confirmAllPending(), 4);
      expect(session.allConfirmed, isTrue);
      expect(session.startTrip(), isTrue);

      final firstNodeId = session.activeNodes.first['node_id'] as String;
      session.toggleNodeCheckIn(firstNodeId);
      expect(session.checkedInNodeIds, contains(firstNodeId));

      final firstChecklistKey = session.checklist.keys.first;
      expect(session.checklist[firstChecklistKey], isFalse);
      session.toggleChecklistItem(firstChecklistKey);
      expect(session.checklist[firstChecklistKey], isTrue);
      session.addChecklistItem('备用充电线');
      expect(session.checklist.containsKey('备用充电线'), isTrue);

      final summary = session.buildShareSummary();
      expect(summary, contains('省博观展'));
      expect(summary, contains('v1'));
    });
  });

  testWidgets('supports quick member strip, route comparison, custom sheet, and checklist UI', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({});
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final session = (await tester.runAsync(TripSession.fromAsset))!;
    await tester.pumpWidget(MaterialApp(home: HomeScreen(session: session)));

    await tester.tap(find.text('离线体验完整流程'));
    await tester.pumpAndSettle();

    expect(find.text('当前视角'), findsOneWidget);
    await tester.tap(find.text('乙').first);
    await tester.pumpAndSettle();
    expect(session.activeMemberId, 'm02');

    final batchBtn = find.text('一键提交其余成员偏好（快速演示）');
    await tester.ensureVisible(batchBtn);
    await tester.pumpAndSettle();
    await tester.tap(batchBtn);
    await tester.pumpAndSettle();
    expect(session.allSubmitted, isTrue);

    await tester.tap(find.text('候选'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('路线对比'));
    await tester.pumpAndSettle();
    expect(find.text('候选路线横向对比'), findsOneWidget);
    await tester.tap(find.byIcon(Icons.close_rounded).last);
    await tester.pumpAndSettle();

    await tester.tap(find.text('新建提案'));
    await tester.pumpAndSettle();
    expect(find.text('新建团队提案路线'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, '黄河咖啡馆');
    await tester.tap(find.text('添加到候选列表'));
    await tester.pumpAndSettle();
    expect(find.text('黄河咖啡馆'), findsOneWidget);
  });
}
