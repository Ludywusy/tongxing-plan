import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'place_guide.dart';
import 'online_room.dart';
import 'room_time.dart';
import 'transport_codes.dart';
import 'trip_session.dart';

// Checked against the app's pubspec by the field-build regression suite.
const fieldBuildVersion = '2.0.2+22';

void main() => runApp(const TongxingApp());

class TongxingApp extends StatelessWidget {
  const TongxingApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      supportedLocales: const [Locale("zh", "CN")],
      title: '同行计划',
      theme: buildAppTheme(),
      home: const AppLoader(),
    );
  }
}

class AppLoader extends StatefulWidget {
  const AppLoader({super.key});

  @override
  State<AppLoader> createState() => _AppLoaderState();
}

class _AppLoaderState extends State<AppLoader> {
  late final Future<TripSession> _session = TripSession.fromAsset();

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<TripSession>(
      future: _session,
      builder: (context, snapshot) {
        if (snapshot.hasError) {
          return Scaffold(
            body: Center(
              child: Padding(
                padding: const EdgeInsets.all(28),
                child: Text('离线样例载入失败：${snapshot.error}'),
              ),
            ),
          );
        }
        if (!snapshot.hasData) {
          return const Scaffold(
            body: Center(
              child: CircularProgressIndicator(color: AppColors.brand),
            ),
          );
        }
        return HomeScreen(session: snapshot.data!);
      },
    );
  }
}

class HomeScreen extends StatefulWidget {
  const HomeScreen({required this.session, super.key});

  final TripSession session;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  bool _offline = false;
  int _tab = 0;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: widget.session,
      builder: (context, _) {
        if (!_offline) {
          return LandingPage(
            session: widget.session,
            onOffline: () => setState(() {
              _offline = true;
              _tab = 0;
            }),
            onOfflineTab: (tab) => setState(() {
              _offline = true;
              _tab = tab;
            }),
            onOnline: () => Navigator.of(context).push(
              MaterialPageRoute<void>(builder: (_) => const OnlineRoomPage()),
            ),
          );
        }
        return OfflineShell(
          session: widget.session,
          selectedTab: _tab,
          onTabChanged: (value) => setState(() => _tab = value),
          onExit: () => setState(() => _offline = false),
        );
      },
    );
  }
}

class LandingPage extends StatelessWidget {
  const LandingPage({
    required this.session,
    required this.onOffline,
    required this.onOnline,
    this.onOfflineTab,
    super.key,
  });

  final TripSession session;
  final VoidCallback onOffline;
  final VoidCallback onOnline;
  final ValueChanged<int>? onOfflineTab;

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.sizeOf(context).width;
    final horizontalPad = width < 400 ? 16.0 : 24.0;
    final textWidth = MediaQuery.textScalerOf(context).scale(181);
    final artWidth = (width.clamp(0, 680) - 2 * horizontalPad - 54 - textWidth)
        .clamp(0.0, 214.0).toDouble();
    return Scaffold(
      backgroundColor: AppColors.paper,
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 680),
            child: SingleChildScrollView(
              padding: EdgeInsets.fromLTRB(
                horizontalPad,
                8,
                horizontalPad,
                28,
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Stack(
                    alignment: Alignment.centerLeft,
                    children: [
                      if (artWidth >= 82) Positioned(
                        right: 0,
                        width: artWidth,
                        height: artWidth * .55,
                        child: const RiverView(),
                      ),
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 18),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const FittedBox(fit: BoxFit.scaleDown, child: Row(
                              mainAxisSize: MainAxisSize.min, children: [
                                AppBrandMark(size: 34),
                                SizedBox(width: 10),
                                Text('同行计划', style: TextStyle(
                                  fontSize: 24, letterSpacing: 1.2,
                                  color: AppColors.ink, fontWeight: FontWeight.w700)),
                                SizedBox(width: 7),
                                Text('测试 $fieldBuildVersion', style: TextStyle(
                                  fontSize: 11, color: AppColors.inkSoft, fontWeight: FontWeight.w500)),
                              ],
                            )),
                            const SizedBox(height: 10),
                            const Text('和朋友一起，定下下一站。', style: TextStyle(
                              fontSize: 13, letterSpacing: .5, color: AppColors.muted)),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  AppCard(
                    padding: const EdgeInsets.symmetric(vertical: 13, horizontal: 6),
                    child: Row(
                      children: [
                        const _HeaderStatCell(label: '联机人数', value: '4 人共同确认'),
                        Container(width: 1, height: 24, color: AppColors.line),
                        _HeaderStatCell(label: '离线进度', value: '${session.submittedMembers.length}/4 已填'),
                        Container(width: 1, height: 24, color: AppColors.line),
                        const _HeaderStatCell(label: '突发预案', value: '4 类场景'),
                      ],
                    ),
                  ),
                  const SizedBox(height: 18),
                  const Text(
                    '开始计划',
                    style: TextStyle(
                      color: AppColors.ink,
                      fontSize: 16, letterSpacing: .4,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 9),
                  ModeOption(
                    icon: Icons.groups_outlined,
                    title: '和朋友一起计划',
                    detail: '创建房间或输入邀请码',
                    badge: '联机同步',
                    tags: const ['偏好草稿', '四人投票', '行程变更'],
                    enabled: true,
                    isPrimary: true,
                    onTap: onOnline,
                  ),
                  const SizedBox(height: 10),
                  ModeOption(
                    icon: Icons.layers_outlined,
                    title: '离线体验完整流程',
                    detail: '一台设备，切换四位成员',
                    badge: '无需网络',
                    tags: const ['匹配评分', '冲突留言', '应急预案'],
                    enabled: true,
                    isPrimary: false,
                    onTap: onOffline,
                  ),
                  const SizedBox(height: 18),
                  const Text(
                    '快捷入口',
                    style: TextStyle(
                      color: AppColors.ink,
                      fontSize: 16, letterSpacing: .4,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 9),
                  Row(
                    children: [
                      Expanded(
                        child: _QuickShortcutTile(
                          icon: Icons.forum_outlined,
                          title: '成员偏好与协商',
                          subtitle: '填写偏好 · 协商分歧',
                          tint: AppColors.sky,
                          iconColor: AppColors.brand,
                          onTap: () => (onOfflineTab ?? (_) => onOffline())(0),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: _QuickShortcutTile(
                          icon: Icons.how_to_vote_outlined,
                          title: '智能评分与投票',
                          subtitle: '对比路线 · 选出方案',
                          tint: AppColors.warmSoft,
                          iconColor: AppColors.amber,
                          onTap: () => (onOfflineTab ?? (_) => onOffline())(2),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      Expanded(
                        child: _QuickShortcutTile(
                          icon: Icons.umbrella_outlined,
                          title: '多场景突发预案',
                          subtitle: '雨天 / 闭馆 / 延误 / 晚到',
                          tint: AppColors.coralSoft,
                          iconColor: AppColors.coralDark,
                          onTap: () => (onOfflineTab ?? (_) => onOffline())(3),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: _QuickShortcutTile(
                          icon: Icons.group_add_outlined,
                          title: '四人联机房间',
                          subtitle: '共同确认 · 变更同步',
                          tint: AppColors.successSoft,
                          iconColor: AppColors.success,
                          onTap: onOnline,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  AppCard(padding:EdgeInsets.zero,child:ListTile(
                    leading:const Icon(Icons.place_outlined,color:AppColors.brand),
                    title:const Text('兰州地点与交通',style:TextStyle(fontWeight:FontWeight.w700,fontSize:15)),
                    subtitle:const Text('查地点、交通方向和模拟费用'),
                    trailing:const Icon(Icons.chevron_right),
                    onTap:()=>Navigator.push(context,MaterialPageRoute<void>(builder:(_)=>const PlaceGuide())),
                  )),
                  const SizedBox(height: 18),
                  AppCard(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            const Icon(
                              Icons.route_outlined,
                              size: 16,
                              color: AppColors.brand,
                            ),
                            const SizedBox(width: 6),
                            const Text(
                              '当前离线样例概览',
                              style: TextStyle(
                                color: AppColors.ink,
                                fontSize: 13,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            const Spacer(),
                            Text(
                              session.fixture['trip_date']?.toString() ?? '',
                              style: const TextStyle(
                                color: AppColors.muted,
                                fontSize: 11.5,
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 10),
                        _LandingSpecRow(
                          label: '集合地点',
                          value: session.originName,
                        ),
                        const SizedBox(height: 5),
                        _LandingSpecRow(
                          label: '共同时间',
                          value: session.commonWindowLabel,
                        ),
                        const SizedBox(height: 5),
                        _LandingSpecRow(
                          label: '候选提案',
                          value:
                              '${session.candidates.length} 条方案（${session.feasibleCandidateCount} 条无冲突）',
                        ),
                        const SizedBox(height: 12),
                        Wrap(
                          crossAxisAlignment: WrapCrossAlignment.center,
                          alignment: WrapAlignment.spaceBetween,
                          children: [
                            const Text(
                              '样例成员',
                              style: TextStyle(
                                color: AppColors.muted,
                                fontSize: 11.5,
                              ),
                            ),

                            ...session.members.map((m) {
                              final id = m['member_id'] as String;
                              return Padding(
                                padding: const EdgeInsets.only(right: 6),
                                child: AppMemberAvatar(
                                  name: m['display_name'] as String,
                                  color: AppColors.avatarColor(id),
                                  size: 26,
                                ),
                              );
                            }),
                            TextButton(
                              onPressed: onOffline,
                              style: TextButton.styleFrom(
                                visualDensity: VisualDensity.compact,
                                foregroundColor: AppColors.brand,
                              ),
                              child: const Text(
                                '进入样例 →',
                                style: TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _HeaderStatCell extends StatelessWidget {
  const _HeaderStatCell({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Expanded(
    child: Column(
      children: [
        Text(
          label,
          style: const TextStyle(color: AppColors.muted, fontSize: 10),
        ),
        const SizedBox(height: 2),
        Text(
          value,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(
            color: AppColors.ink,
            fontSize: 11.5,
            fontWeight: FontWeight.w700,
          ),
        ),
      ],
    ),
  );
}

class _QuickShortcutTile extends StatelessWidget {
  const _QuickShortcutTile({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.tint,
    required this.iconColor,
    required this.onTap,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final Color tint;
  final Color iconColor;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Material(
    color: Colors.transparent,
    borderRadius: BorderRadius.circular(12),
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: AppCard(
        padding: const EdgeInsets.all(12),
        radius: 12,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              width: 32,
              height: 32,
              decoration: BoxDecoration(
                color: tint,
                borderRadius: BorderRadius.circular(8),
              ),
              child: Icon(icon, size: 17, color: iconColor),
            ),
            const SizedBox(height: 8),
            Text(
              title,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                color: AppColors.ink,
                fontSize: 13.5,
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 2),
            Text(
              subtitle,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(color: AppColors.muted, fontSize: 10.5),
            ),
          ],
        ),
      ),
    ),
  );
}

class _LandingSpecRow extends StatelessWidget {
  const _LandingSpecRow({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      SizedBox(
        width: 68,
        child: Text(
          label,
          style: const TextStyle(color: AppColors.muted, fontSize: 12),
        ),
      ),
      Expanded(
        child: Text(
          value,
          style: const TextStyle(
            color: AppColors.ink,
            fontSize: 12.5,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    ],
  );
}

class ModeOption extends StatelessWidget {
  const ModeOption({
    required this.icon,
    required this.title,
    required this.detail,
    required this.badge,
    required this.enabled,
    required this.onTap,
    this.tags = const [],
    this.isPrimary = true,
    super.key,
  });

  final IconData icon;
  final String title;
  final String detail;
  final String badge;
  final bool enabled;
  final List<String> tags;
  final bool isPrimary;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(14),
        child: AppCard(
          padding: const EdgeInsets.all(15),
          backgroundColor: isPrimary ? const Color(0xFFF3F7FC) : AppColors.surface,
          borderColor: isPrimary ? AppColors.skyLine : AppColors.line,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Container(
                    width: 44,
                    height: 44,
                    decoration: BoxDecoration(
                      color: isPrimary ? AppColors.accentSoft : AppColors.warmSoft,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Icon(
                      icon,
                      color: isPrimary ? AppColors.brand : AppColors.amber,
                      size: 22,
                    ),
                  ),
                  const SizedBox(width: 13),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Row(
                          children: [
                            Flexible(
                              child: Text(
                                title,
                                style: const TextStyle(
                                  color: AppColors.ink,
                                  fontSize: 16,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ),
                            if (MediaQuery.sizeOf(context).width >= 370 &&
                                MediaQuery.textScalerOf(context).scale(16) <= 17) ...[
                            const SizedBox(width: 8),
                            AppPill(
                              label: badge,
                              backgroundColor: isPrimary
                                  ? AppColors.surface
                                  : AppColors.paper,
                              foregroundColor: isPrimary
                                  ? AppColors.brand
                                  : AppColors.muted,
                              fontSize: 10,
                            ),
                            ],
                          ],
                        ),
                        const SizedBox(height: 4),
                        Text(
                          detail,
                          style: const TextStyle(
                            color: AppColors.muted,
                            fontSize: 12,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 6),
                  Icon(
                    enabled ? Icons.chevron_right_rounded : Icons.lock_outline,
                    color: AppColors.muted,
                    size: 22,
                  ),
                ],
              ),
              if (tags.isNotEmpty) ...[
                const SizedBox(height: 10),
                Padding(
                  padding: const EdgeInsets.only(left: 57),
                  child: Text(tags.join('  ·  '), style: const TextStyle(
                    color: AppColors.muted, fontSize: 11.5, height: 1.4)),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class OfflineShell extends StatelessWidget {
  const OfflineShell({
    required this.session,
    required this.selectedTab,
    required this.onTabChanged,
    required this.onExit,
    super.key,
  });

  final TripSession session;
  final int selectedTab;
  final ValueChanged<int> onTabChanged;
  final VoidCallback onExit;

  @override
  Widget build(BuildContext context) {
    final pages = [
      GroupPage(session: session, onOpenTab: onTabChanged),
      PreferencesPage(session: session),
      CandidatePage(session: session, onOpenTab: onTabChanged),
      ChangesPage(session: session, onOpenTab: onTabChanged),
    ];
    final member = session.activeMember;
    final name = member['display_name'] as String;
    final phaseText = switch (session.phase) {
      TripPhase.collecting => '离线 · 偏好与投票',
      TripPhase.confirming => '离线 · 版本确认 ${session.currentVersion}',
      TripPhase.executing => '离线 · 行程执行 ${session.currentVersion}',
    };
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 16,
        title: Row(
          children: [
            const AppBrandMark(size: 32),
            const SizedBox(width: 10),
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  '同行计划',
                  style: TextStyle(
                    fontSize: 15,
                    fontWeight: FontWeight.w700,
                    height: 1.15,
                  ),
                ),
                Text(
                  phaseText,
                  style: const TextStyle(
                    fontSize: 10.5,
                    color: AppColors.muted,
                    fontWeight: FontWeight.w500,
                  ),
                ),
              ],
            ),
          ],
        ),
        actions: [
          PopupMenuButton<String>(
            tooltip: '切换模拟成员',
            initialValue: session.activeMemberId,
            onSelected: session.setActiveMember,
            itemBuilder: (context) => session.members.map((person) {
              final id = person['member_id'] as String;
              return PopupMenuItem(
                value: id,
                child: Row(
                  children: [
                    AppMemberAvatar(
                      name: person['display_name'] as String,
                      color: AppColors.avatarColor(id),
                      size: 30,
                    ),
                    const SizedBox(width: 9),
                    Text(
                      '${person['display_name']} · ${id == 'm01' ? '发起人' : '成员'}',
                    ),
                    const Spacer(),
                    if (id == session.activeMemberId)
                      const Icon(Icons.check, size: 18, color: AppColors.brand),
                  ],
                ),
              );
            }).toList(),
            child: Container(
              margin: const EdgeInsets.symmetric(vertical: 8),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(
                color: AppColors.paper,
                borderRadius: BorderRadius.circular(20),
                border: Border.all(color: AppColors.line),
              ),
              child: Row(
                children: [
                  AppMemberAvatar(
                    name: name,
                    color: AppColors.avatarColor(session.activeMemberId),
                    size: 24,
                  ),
                  const SizedBox(width: 6),
                  Text(
                    name,
                    style: const TextStyle(
                      fontSize: 12.5,
                      color: AppColors.ink,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const Icon(
                    Icons.expand_more,
                    size: 16,
                    color: AppColors.muted,
                  ),
                ],
              ),
            ),
          ),
          IconButton(
            tooltip: '重置离线演示',
            onPressed: () async {
              final confirmed =
                  await showDialog<bool>(
                    context: context,
                    builder: (context) => AlertDialog(
                      title: const Text('重置离线演示？'),
                      content: const Text('将恢复 4 位成员的初始偏好、投票、留言与行程版本。'),
                      actions: [
                        TextButton(
                          onPressed: () => Navigator.pop(context, false),
                          child: const Text('取消'),
                        ),
                        FilledButton(
                          onPressed: () => Navigator.pop(context, true),
                          child: const Text('确认重置'),
                        ),
                      ],
                    ),
                  ) ??
                  false;
              if (!confirmed || !context.mounted) return;
              session.resetSession();
              onTabChanged(0);
              _notice(context, '已重置为初始演示状态。');
            },
            icon: const Icon(Icons.restart_alt_rounded, size: 20),
          ),
          IconButton(
            tooltip: '返回首页',
            onPressed: onExit,
            icon: const Icon(Icons.close_rounded, size: 20),
          ),
          const SizedBox(width: 2),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            _QuickMemberStrip(session: session),
            Expanded(
              child: IndexedStack(index: selectedTab, children: pages),
            ),
          ],
        ),
      ),
      bottomNavigationBar: Container(
        decoration: const BoxDecoration(
          border: Border(top: BorderSide(color: AppColors.line)),
        ),
        child: NavigationBar(
          selectedIndex: selectedTab,
          onDestinationSelected: onTabChanged,
          height: 66,
          destinations: [
            NavigationDestination(
              icon: Badge(
                isLabelVisible:
                    session.allCandidatesConflicting || !session.hasCommonWindow,
                backgroundColor: AppColors.coral,
                child: const Icon(Icons.group_outlined),
              ),
              selectedIcon: const Icon(Icons.group),
              label: '群组',
            ),
            NavigationDestination(
              icon: Badge(
                isLabelVisible: !session.allSubmitted,
                label: Text('${4 - session.submittedMembers.length}'),
                backgroundColor: AppColors.coral,
                child: const Icon(Icons.tune_outlined),
              ),
              selectedIcon: const Icon(Icons.tune),
              label: '偏好',
            ),
            NavigationDestination(
              icon: Badge(
                isLabelVisible:
                    session.allSubmitted &&
                    session.phase != TripPhase.executing,
                label: Text('${session.feasibleCandidateCount}'),
                backgroundColor: AppColors.brand,
                child: const Icon(Icons.map_outlined),
              ),
              selectedIcon: const Icon(Icons.map),
              label: '候选',
            ),
            NavigationDestination(
              icon: Badge(
                isLabelVisible:
                    session.phase == TripPhase.executing &&
                    !session.rainApplied,
                backgroundColor: AppColors.amber,
                child: const Icon(Icons.cloud_outlined),
              ),
              selectedIcon: const Icon(Icons.cloud),
              label: '变更',
            ),
          ],
        ),
      ),
    );
  }
}

class _QuickMemberStrip extends StatelessWidget {
  const _QuickMemberStrip({required this.session});

  final TripSession session;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(16, 6, 16, 8),
      decoration: const BoxDecoration(
        color: AppColors.surface,
        border: Border(bottom: BorderSide(color: AppColors.line)),
      ),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 640),
          child: Row(
            children: [
              const Text(
                '当前视角',
                style: TextStyle(
                  color: AppColors.muted,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Row(
                  children: session.members.map((person) {
                    final id = person['member_id'] as String;
                    final display = person['display_name'] as String;
                    final active = session.activeMemberId == id;
                    final done = switch (session.phase) {
                      TripPhase.collecting => session.submittedMembers
                          .contains(id),
                      TripPhase.confirming => session.confirmedMembers
                          .contains(id),
                      TripPhase.executing => true,
                    };
                    return Expanded(
                      child: Padding(
                        padding: const EdgeInsets.only(right: 5),
                        child: InkWell(
                          onTap: () => session.setActiveMember(id),
                          borderRadius: BorderRadius.circular(20),
                          child: AnimatedContainer(
                            duration: const Duration(milliseconds: 160),
                            padding: const EdgeInsets.symmetric(
                              horizontal: 6,
                              vertical: 4,
                            ),
                            decoration: BoxDecoration(
                              color: active ? AppColors.brand : AppColors.paper,
                              borderRadius: BorderRadius.circular(20),
                              border: Border.all(
                                color: active
                                    ? AppColors.brand
                                    : AppColors.line,
                              ),
                            ),
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.center,
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                AppMemberAvatar(
                                  name: display,
                                  color: AppColors.avatarColor(id),
                                  size: 19,
                                ),
                                const SizedBox(width: 4),
                                Flexible(
                                  child: Text(
                                    display,
                                    overflow: TextOverflow.ellipsis,
                                    style: TextStyle(
                                      color: active
                                          ? Colors.white
                                          : AppColors.ink,
                                      fontSize: 11,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                ),
                                if (done) ...[
                                  const SizedBox(width: 2),
                                  Icon(
                                    Icons.check_circle,
                                    size: 12,
                                    color: active
                                        ? AppColors.gold
                                        : AppColors.success,
                                  ),
                                ],
                              ],
                            ),
                          ),
                        ),
                      ),
                    );
                  }).toList(),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class GroupPage extends StatelessWidget {
  const GroupPage({required this.session, required this.onOpenTab, super.key});

  final TripSession session;
  final ValueChanged<int> onOpenTab;

  @override
  Widget build(BuildContext context) {
    final submitted = session.submittedMembers.length;
    final step = switch (session.phase) {
      TripPhase.collecting => session.allSubmitted ? 1 : 0,
      TripPhase.confirming => 2,
      TripPhase.executing => 3,
    };
    final minCost = session.lowestFeasibleCost ?? session.minimumBudgetCap;
    final diagnostics = session.conflictDiagnostics();

    return _PageFrame(
      children: [
        AppPhaseStepper(currentStep: step),
        const SizedBox(height: 16),
        const _Eyebrow(
          label: '周六 · 11 月 21 日',
          icon: Icons.calendar_today_outlined,
        ),
        const SizedBox(height: 8),
        const Text('兰州半日游', style: _pageTitle),
        const SizedBox(height: 4),
        Text(
          '${session.originName}出发 · ${session.members.length} 位同行者',
          style: _bodyMuted,
        ),
        const SizedBox(height: 16),
        TripSummaryCard(session: session),
        const SizedBox(height: 14),
        _GroupIntersectionBanner(session: session, diagnostics: diagnostics),
        const SizedBox(height: 18),
        Row(
          children: [
            const Text('同行成员填报明细', style: _sectionTitle),
            const Spacer(),
            AppPill(
              label: '$submitted / ${session.members.length} 已提交',
              backgroundColor: session.allSubmitted
                  ? AppColors.successSoft
                  : AppColors.sky,
              foregroundColor: session.allSubmitted
                  ? AppColors.success
                  : AppColors.brand,
            ),
          ],
        ),
        const SizedBox(height: 10),
        ...session.members.map((member) {
          final id = member['member_id'] as String;
          final current = session.activeMemberId == id;
          final sent = session.submittedMembers.contains(id);
          final pref = session.preference(id);
          return Padding(
            padding: const EdgeInsets.only(bottom: 9),
            child: Material(
              color: Colors.transparent,
              borderRadius: BorderRadius.circular(14),
              child: InkWell(
                onTap: () => session.setActiveMember(id),
                borderRadius: BorderRadius.circular(14),
                child: AppCard(
                  padding: const EdgeInsets.all(13),
                  radius: 14,
                  borderColor: current ? AppColors.brand : AppColors.line,
                  borderWidth: current ? 1.5 : 1,
                  backgroundColor: current
                      ? AppColors.field
                      : Colors.white,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          AppMemberAvatar(
                            name: member['display_name'] as String,
                            color: AppColors.avatarColor(id),
                            size: 38,
                            completed: sent,
                            showBadge: true,
                          ),
                          const SizedBox(width: 11),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    Text(
                                      member['display_name'] as String,
                                      style: const TextStyle(
                                        color: AppColors.ink,
                                        fontWeight: FontWeight.w700,
                                        fontSize: 14.5,
                                      ),
                                    ),
                                    if (id == 'm01') ...[
                                      const SizedBox(width: 6),
                                      const AppPill(
                                        label: '发起人',
                                        backgroundColor: AppColors.sky,
                                        foregroundColor: AppColors.brand,
                                        fontSize: 10,
                                      ),
                                    ],
                                    if (current) ...[
                                      const SizedBox(width: 6),
                                      const AppPill(
                                        label: '当前',
                                        backgroundColor: AppColors.brand,
                                        foregroundColor: Colors.white,
                                        fontSize: 10,
                                      ),
                                    ],
                                  ],
                                ),
                                const SizedBox(height: 3),
                                Text(
                                  _preferenceSummary(session, id),
                                  style: const TextStyle(
                                    color: AppColors.muted,
                                    fontSize: 11.5,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          AppPill(
                            label: sent ? '已提交' : '待提交',
                            icon: sent
                                ? Icons.check_circle_outline
                                : Icons.schedule_rounded,
                            backgroundColor: sent
                                ? AppColors.successSoft
                                : AppColors.paper,
                            foregroundColor: sent
                                ? AppColors.success
                                : AppColors.muted,
                            fontSize: 10.5,
                          ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      Wrap(
                        spacing: 6,
                        runSpacing: 4,
                        children: [
                          AppPill(
                            label:
                                '返程 ${RoomTime.format(pref.endAt).split(' ').last}',
                            backgroundColor: AppColors.paper,
                            foregroundColor: AppColors.muted,
                            fontSize: 10,
                          ),
                          AppPill(
                            label:
                                '步行 ≤${(pref.walkTolerance / 1000).toStringAsFixed(1)}km',
                            backgroundColor: AppColors.paper,
                            foregroundColor: AppColors.muted,
                            fontSize: 10,
                          ),
                          if (pref.interests.isNotEmpty)
                            AppPill(
                              label:
                                  '想做：${pref.interests.map(_interestLabel).join('、')}',
                              backgroundColor: AppColors.sky,
                              foregroundColor: AppColors.inkSoft,
                              fontSize: 10,
                            ),
                          if (pref.taboos.isNotEmpty)
                            AppPill(
                              label:
                                  '忌：${pref.taboos.map(_placeName).join('、')}',
                              backgroundColor: AppColors.coralSoft,
                              foregroundColor: AppColors.coralDark,
                              fontSize: 10,
                            ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ),
          );
        }),
        const SizedBox(height: 8),
        PrimaryButton(
          label: session.submittedMembers.contains(session.activeMemberId)
              ? '修改我的偏好'
              : '填写我的偏好',
          icon: Icons.tune_rounded,
          onPressed: () => onOpenTab(1),
        ),
        if (session.phase == TripPhase.collecting && !session.allSubmitted) ...[
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: () {
              final count = session.submitAllPending();
              if (count > 0) {
                _notice(context, '已按当前默认偏好一键提交 $count 位成员，可直接对比路线。');
              } else {
                _notice(context, '请检查部分成员的偏好是否填写完整。');
              }
            },
            icon: const Icon(Icons.bolt_rounded, size: 18),
            label: const Text('一键提交其余成员偏好（快速演示）'),
          ),
        ],
        const SizedBox(height: 20),
        _NegotiationBoardCard(session: session),
        const SizedBox(height: 20),
        SectionHeading(
          title: '今天的计划',
          action: '查看候选',
          onAction: () => onOpenTab(2),
        ),
        const SizedBox(height: 10),
        Row(
          children: [
            _PlanMetric(
              value: session.commonWindowLabel,
              label: '共同可用时间',
              icon: Icons.near_me_outlined,
              alert: !session.hasCommonWindow,
            ),
            const SizedBox(width: 9),
            _PlanMetric(
              value:
                  '${session.feasibleCandidateCount}/${session.candidates.length} 条',
              label: '可行路线',
              icon: Icons.alt_route_rounded,
              alert: session.allCandidatesConflicting,
            ),
            const SizedBox(width: 9),
            _PlanMetric(
              value: '¥${minCost ~/ 100} 起',
              label: '人均预算',
              icon: Icons.payments_outlined,
            ),
          ],
        ),
      ],
    );
  }
}

class _NegotiationBoardCard extends StatefulWidget {
  const _NegotiationBoardCard({required this.session});

  final TripSession session;

  @override
  State<_NegotiationBoardCard> createState() => _NegotiationBoardCardState();
}

class _NegotiationBoardCardState extends State<_NegotiationBoardCard> {
  final _controller = TextEditingController();
  String _topic = '时间协商';

  static const _topics = ['时间协商', '预算调整', '交通妥协', '禁忌说明'];
  static const _quickPhrases = [
    '我可以晚半小时返程',
    '预算可上浮 ¥15 以内',
    '支持拼车或公交出行',
    '优先选评分最高方案',
  ];

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _send() {
    final text = _controller.text.trim();
    if (text.isEmpty) return;
    widget.session.addMessage(text, topic: _topic);
    _controller.clear();
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    final activeName = session.activeMember['display_name'] as String;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(
                Icons.forum_outlined,
                size: 18,
                color: AppColors.brand,
              ),
              const SizedBox(width: 7),
              const Expanded(
                child: Text(
                  '冲突协商与团队留言板',
                  style: TextStyle(
                    color: AppColors.ink,
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              AppPill(
                label: '${session.messages.length} 条留言',
                backgroundColor: AppColors.paper,
                foregroundColor: AppColors.muted,
                fontSize: 10.5,
              ),
            ],
          ),
          const SizedBox(height: 6),
          const Text(
            '当方案存在冲突时，每位成员都可公开查看他人填报并在此沟通妥协方向。',
            style: TextStyle(color: AppColors.muted, fontSize: 11.5),
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: _topics
                .map(
                  (t) => _QuickPresetChip(
                    label: t,
                    selected: _topic == t,
                    onTap: () => setState(() => _topic = t),
                  ),
                )
                .toList(),
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: _quickPhrases
                .map(
                  (p) => ActionChip(
                    label: Text(p, style: const TextStyle(fontSize: 11)),
                    visualDensity: VisualDensity.compact,
                    onPressed: () {
                      _controller.text = p;
                      _send();
                    },
                  ),
                )
                .toList(),
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _controller,
                  decoration: InputDecoration(
                    hintText: '以「$activeName」身份留言协调...',
                    isDense: true,
                  ),
                  onSubmitted: (_) => _send(),
                ),
              ),
              const SizedBox(width: 8),
              FilledButton(
                onPressed: _send,
                style: FilledButton.styleFrom(
                  minimumSize: const Size(64, 42),
                  padding: const EdgeInsets.symmetric(horizontal: 14),
                ),
                child: const Text('发送'),
              ),
            ],
          ),
          if (session.messages.isNotEmpty) ...[
            const SizedBox(height: 12),
            const Divider(height: 1),
            const SizedBox(height: 10),
            ...session.messages.reversed.map(
              (msg) => Padding(
                padding: const EdgeInsets.only(bottom: 9),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    AppMemberAvatar(
                      name: msg.authorName,
                      color: AppColors.avatarColor(msg.memberId),
                      size: 28,
                    ),
                    const SizedBox(width: 9),
                    Expanded(
                      child: Container(
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: AppColors.paper,
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                Text(
                                  msg.authorName,
                                  style: const TextStyle(
                                    color: AppColors.ink,
                                    fontSize: 12,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                                const SizedBox(width: 6),
                                AppPill(
                                  label: msg.topic,
                                  backgroundColor: Colors.white,
                                  foregroundColor: AppColors.brand,
                                  fontSize: 9.5,
                                ),
                                const Spacer(),
                                Text(
                                  RoomTime.format(msg.createdAt),
                                  style: const TextStyle(
                                    color: AppColors.muted,
                                    fontSize: 10,
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 4),
                            Text(
                              msg.content,
                              style: const TextStyle(
                                color: AppColors.ink,
                                fontSize: 12.5,
                                height: 1.4,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class TripSummaryCard extends StatelessWidget {
  const TripSummaryCard({required this.session, super.key});

  final TripSession session;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(18),
    decoration: BoxDecoration(
      color: AppColors.sky,
      borderRadius: BorderRadius.circular(14),
    ),
    child: Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                '集合与出发信息',
                style: TextStyle(
                  color: AppColors.ink,
                  fontSize: 16,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  const Icon(
                    Icons.location_on_outlined,
                    size: 15,
                    color: AppColors.gold,
                  ),
                  const SizedBox(width: 4),
                  Flexible(
                    child: Text(
                      '${session.originName} · 集合点',
                      style: const TextStyle(
                        color: AppColors.inkSoft,
                        fontSize: 12,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
                decoration: BoxDecoration(
                  color: AppColors.surface,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(
                      Icons.schedule_rounded,
                      size: 13,
                      color: AppColors.gold,
                    ),
                    const SizedBox(width: 5),
                    Text(
                      '共同窗口 ${session.commonWindowLabel}',
                      style: const TextStyle(
                        color: AppColors.ink,
                        fontSize: 11,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
        const SizedBox(width: 12),
        SizedBox(
          width: 64,
          height: 64,
          child: CustomPaint(painter: _CompassPainter()),
        ),
      ],
    ),
  );
}

class _GroupIntersectionBanner extends StatelessWidget {
  const _GroupIntersectionBanner({
    required this.session,
    required this.diagnostics,
  });

  final TripSession session;
  final List<String> diagnostics;

  @override
  Widget build(BuildContext context) {
    final transports = session.commonTransports;
    final transportLabel = transports.isEmpty
        ? '无共同交通方式'
        : transports.map((t) => _transportName(t)).join('、');
    final conflict =
        !session.hasCommonWindow ||
        transports.isEmpty ||
        session.allCandidatesConflicting;

    return AppCard(
      padding: const EdgeInsets.all(14),
      radius: 12,
      backgroundColor: conflict ? AppColors.coralSoft : AppColors.sky,
      borderColor: conflict ? AppColors.roseLine : AppColors.skyLine,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            conflict ? Icons.warning_amber_rounded : Icons.hub_outlined,
            size: 19,
            color: conflict ? AppColors.coralDark : AppColors.brand,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  conflict ? '当前团队条件存在冲突（建议下方协商）' : '四人实时条件交集',
                  style: TextStyle(
                    color: conflict ? AppColors.coralDark : AppColors.ink,
                    fontSize: 12.5,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  '共同时间：${session.commonWindowLabel} · 共同交通：$transportLabel · 最低预算上限：¥${session.minimumBudgetCap ~/ 100}',
                  style: TextStyle(
                    color: conflict ? AppColors.coralDark : AppColors.inkSoft,
                    fontSize: 11.5,
                    height: 1.4,
                  ),
                ),
                if (diagnostics.isNotEmpty) ...[
                  const SizedBox(height: 6),
                  ...diagnostics.map(
                    (line) => Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: Text(
                        '• $line',
                        style: const TextStyle(
                          color: AppColors.coralDark,
                          fontSize: 11,
                          height: 1.4,
                        ),
                      ),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _CompassPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width / 2, size.height / 2);
    final ring = Paint()
      ..color = AppColors.brand.withValues(alpha: .38)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1;
    canvas.drawCircle(center, 28, ring);
    canvas.drawCircle(center, 19, ring);
    final accent = Paint()..color = AppColors.gold;
    final path = Path()
      ..moveTo(center.dx, 8)
      ..lineTo(center.dx + 9, center.dy + 8)
      ..lineTo(center.dx, center.dy + 2)
      ..lineTo(center.dx - 9, center.dy + 8)
      ..close();
    canvas.drawPath(path, accent);
    canvas.drawCircle(center, 2.5, Paint()..color = Colors.white);
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}

class PreferencesPage extends StatelessWidget {
  const PreferencesPage({required this.session, super.key});

  final TripSession session;

  @override
  Widget build(BuildContext context) {
    final id = session.activeMemberId;
    final member = session.member(id);
    final pref = session.preference(id);
    final submitted = session.submittedMembers.contains(id);
    final durationMinutes = pref.endAt.difference(pref.startAt).inMinutes;
    final durationLabel = durationMinutes > 0
        ? '共 ${(durationMinutes / 60).toStringAsFixed(1)} 小时'
        : '时间无效';
    final matchingCount = session.candidates.where((item) {
      final costs = Map<String, dynamic>.from(item['cost_per_member'] as Map);
      final cost = costs[id] as int? ?? 0;
      return cost <= pref.budgetCap;
    }).length;

    if (session.phase != TripPhase.collecting) {
      return _PageFrame(
        children: [
          Text('${member['display_name']}，你的偏好', style: _pageTitle),
          const SizedBox(height: 16),
          _InfoBanner(
            icon: Icons.lock_outline,
            title: '偏好已锁定',
            detail: _preferenceSummary(session, id),
          ),
          if (session.isOrganizer && session.phase == TripPhase.confirming) ...[
            const SizedBox(height: 16),
            PrimaryButton(
              label: '退回修改偏好',
              icon: Icons.edit_outlined,
              onPressed: session.reopenPreferences,
            ),
          ],
        ],
      );
    }

    return _PageFrame(
      children: [
        const _Eyebrow(label: '第二步 · 每个人的节奏', icon: Icons.tune_rounded),
        const SizedBox(height: 8),
        Text('${member['display_name']}，你的偏好', style: _pageTitle),
        const SizedBox(height: 4),
        const Text('所有成员的填写内容对团队可见，便于发现并协商冲突。', style: _bodyMuted),
        const SizedBox(height: 16),
        FieldSection(
          icon: Icons.schedule_rounded,
          title: '可出行时间',
          subtitle: '包含出发与返程 · 支持跨天 · Asia/Shanghai',
          trailing: AppPill(
            label: durationLabel,
            backgroundColor: durationMinutes > 0
                ? AppColors.sky
                : AppColors.coralSoft,
            foregroundColor: durationMinutes > 0
                ? AppColors.brand
                : AppColors.coralDark,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Expanded(
                    child: _DateTimeTile(
                      label: '最早出发',
                      value: pref.startAt,
                      onTap: () => _chooseDateTime(context, session, id, true),
                    ),
                  ),
                  const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 9),
                    child: Icon(
                      Icons.arrow_forward,
                      size: 17,
                      color: AppColors.muted,
                    ),
                  ),
                  Expanded(
                    child: _DateTimeTile(
                      label: '最晚返程',
                      value: pref.endAt,
                      onTap: () => _chooseDateTime(context, session, id, false),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 6,
                runSpacing: 4,
                children: [
                  _QuickPresetChip(
                    label: '13:00–17:30',
                    onTap: () =>
                        _applyTimePreset(session, id, 21, 13, 0, 21, 17, 30),
                  ),
                  _QuickPresetChip(
                    label: '13:30–18:00',
                    onTap: () =>
                        _applyTimePreset(session, id, 21, 13, 30, 21, 18, 0),
                  ),
                  _QuickPresetChip(
                    label: '跨天 · 次日10:00',
                    onTap: () =>
                        _applyTimePreset(session, id, 21, 13, 30, 22, 10, 0),
                  ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        FieldSection(
          icon: Icons.account_balance_wallet_outlined,
          title: '个人预算上限',
          subtitle: '含往返交通 · 当前预算匹配 $matchingCount/${session.candidates.length} 条候选',
          trailing: Text(
            '¥${pref.budgetCap ~/ 100}',
            style: const TextStyle(
              color: AppColors.ink,
              fontSize: 21,
              fontWeight: FontWeight.w800,
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Slider(
                value: pref.budgetCap.clamp(3000, 20000).toDouble(),
                min: 3000,
                max: 20000,
                divisions: 34,
                activeColor: AppColors.brand,
                inactiveColor: AppColors.line,
                label: '¥${pref.budgetCap ~/ 100}',
                onChanged: (value) => session.updateBudget(id, value.round()),
              ),
              Wrap(
                spacing: 6,
                runSpacing: 4,
                children: [
                  for (final yuan in [60, 80, 100, 150])
                    _QuickPresetChip(
                      label: '¥$yuan',
                      selected: pref.budgetCap == yuan * 100,
                      onTap: () => session.updateBudget(id, yuan * 100),
                    ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        FieldSection(
          icon: Icons.directions_walk_rounded,
          title: '单日步行耐受',
          subtitle: '用于评估步行接驳强度',
          trailing: AppPill(
            label: '${(pref.walkTolerance / 1000).toStringAsFixed(1)} km',
            backgroundColor: AppColors.sky,
            foregroundColor: AppColors.brand,
          ),
          child: Slider(
            value: pref.walkTolerance.clamp(1000, 6000).toDouble(),
            min: 1000,
            max: 6000,
            divisions: 10,
            activeColor: AppColors.inkSoft,
            inactiveColor: AppColors.line,
            label: '${(pref.walkTolerance / 1000).toStringAsFixed(1)} km',
            onChanged: (value) => session.updateWalkTolerance(id, value.round()),
          ),
        ),
        const SizedBox(height: 12),
        FieldSection(
          icon: Icons.directions_transit_outlined,
          title: '可接受的交通',
          subtitle: '至少选择一种',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 4,
                children: [
                  _ChoiceChip(
                    label: '地铁',
                    icon: Icons.subway_outlined,
                    selected: pref.transport.contains('metro'),
                    onTap: () => session.toggleTransport(id, 'metro'),
                  ),
                  _ChoiceChip(
                    label: '步行',
                    icon: Icons.directions_walk_rounded,
                    selected: pref.transport.contains('walk'),
                    onTap: () => session.toggleTransport(id, 'walk'),
                  ),
                  _ChoiceChip(
                    label: '公交',
                    icon: Icons.directions_bus_outlined,
                    selected: pref.transport.contains('bus'),
                    onTap: () => session.toggleTransport(id, 'bus'),
                  ),
                  _ChoiceChip(
                    label: '打车',
                    icon: Icons.local_taxi_outlined,
                    selected: pref.transport.contains('taxi'),
                    onTap: () => session.toggleTransport(id, 'taxi'),
                  ),
                  _ChoiceChip(
                    label: '自行车',
                    icon: Icons.pedal_bike_outlined,
                    selected: pref.transport.contains('bicycle'),
                    onTap: () => session.toggleTransport(id, 'bicycle'),
                  ),
                  _ChoiceChip(
                    label: '其他',
                    icon: Icons.more_horiz_rounded,
                    selected: pref.transport.contains('other'),
                    onTap: () => session.toggleTransport(id, 'other'),
                  ),
                ],
              ),
              if (pref.transport.contains('other')) ...[
                const SizedBox(height: 10),
                TextFormField(
                  initialValue: pref.customTransport,
                  onChanged: (value) => session.updateCustomTransport(id, value),
                  decoration: const InputDecoration(
                    labelText: '填写其他交通方式',
                    hintText: '例如：共享电动车',
                    isDense: true,
                  ),
                ),
              ],
            ],
          ),
        ),
        const SizedBox(height: 12),
        FieldSection(
          icon: Icons.favorite_border_rounded,
          title: '想做的事',
          subtitle: '用于计算行程相似性匹配分，不作为硬性门槛',
          child: Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              for (final entry in const {
                'movie': ('看电影', Icons.movie_outlined),
                'shopping': ('逛街', Icons.shopping_bag_outlined),
                'photo': ('摄影', Icons.photo_camera_outlined),
                'outdoor': ('户外', Icons.park_outlined),
                'exhibition': ('展览', Icons.palette_outlined),
                'museum': ('逛博物馆', Icons.museum_outlined),
                'craft': ('手作', Icons.handyman_outlined),
              }.entries)
                _ChoiceChip(
                  label: entry.value.$1,
                  icon: entry.value.$2,
                  selected: pref.interests.contains(entry.key),
                  onTap: () => session.toggleInterest(id, entry.key),
                ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        FieldSection(
          icon: Icons.do_not_disturb_alt_outlined,
          title: '不想去的地点',
          subtitle: '命中时会拦住对应路线',
          child: Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              for (final entry in const {
                'photo_studio': '摄影体验馆',
                'plaza': '户外广场',
                'gallery': '展览馆',
                'workshop': '手作工坊',
                'mall': '商场',
                'yellow_river': '黄河边',
                'museum': '博物馆',
              }.entries)
                _ChoiceChip(
                  label: entry.value,
                  selected: pref.taboos.contains(entry.key),
                  onTap: () => session.toggleTaboo(id, entry.key),
                  danger: true,
                ),
            ],
          ),
        ),
        const SizedBox(height: 18),
        PrimaryButton(
          label: submitted ? '已保存 · 再次提交' : '保存我的偏好',
          icon: Icons.check_rounded,
          onPressed: () {
            if (!pref.endAt.isAfter(pref.startAt)) {
              _notice(context, '最晚返程要晚于最早出发。');
              return;
            }
            if (pref.transport.isEmpty) {
              _notice(context, '请至少选择一种可接受的交通方式。');
              return;
            }
            if (pref.transport.contains('other') &&
                pref.customTransport.trim().isEmpty) {
              _notice(context, '请填写“其他”交通方式。');
              return;
            }
            session.submitPreferences();
            _notice(context, '${member['display_name']}的偏好已保存在本机。');
          },
        ),
        const SizedBox(height: 12),
        const Center(
          child: Text(
            '预算口径：个人承担 · 包含往返交通',
            style: TextStyle(color: AppColors.muted, fontSize: 11),
          ),
        ),
      ],
    );
  }

  void _applyTimePreset(
    TripSession session,
    String id,
    int startDay,
    int startHour,
    int startMinute,
    int endDay,
    int endHour,
    int endMinute,
  ) {
    final base = RoomTime.toWallTime(session.preference(id).startAt);
    session.updateWindow(
      id,
      startAt: RoomTime.fromWallTime(
        DateTime.utc(base.year, base.month, startDay, startHour, startMinute),
      ),
      endAt: RoomTime.fromWallTime(
        DateTime.utc(base.year, base.month, endDay, endHour, endMinute),
      ),
    );
  }

  Future<void> _chooseDateTime(
    BuildContext context,
    TripSession session,
    String id,
    bool start,
  ) async {
    final pref = session.preference(id);
    final initial = RoomTime.toWallTime(start ? pref.startAt : pref.endAt);
    final date = await showDatePicker(
      context: context,
      initialDate: DateTime(initial.year, initial.month, initial.day),
      firstDate: DateTime(2026, 1, 1),
      lastDate: DateTime(2035, 12, 31),
      helpText: start ? '选择最早出发日期' : '选择最晚返程日期',
    );
    if (date == null || !context.mounted) return;
    final chosen = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: initial.hour, minute: initial.minute),
      helpText: start ? '选择最早出发时间' : '选择最晚返程时间',
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child!,
      ),
    );
    if (chosen == null) return;
    final value = RoomTime.fromWallTime(
      DateTime.utc(date.year, date.month, date.day, chosen.hour, chosen.minute),
    );
    session.updateWindow(
      id,
      startAt: start ? value : null,
      endAt: start ? null : value,
    );
  }
}

class _QuickPresetChip extends StatelessWidget {
  const _QuickPresetChip({
    required this.label,
    required this.onTap,
    this.selected = false,
  });

  final String label;
  final VoidCallback onTap;
  final bool selected;

  @override
  Widget build(BuildContext context) => InkWell(
    onTap: onTap,
    borderRadius: BorderRadius.circular(8),
    child: Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: selected ? AppColors.accentSoft : AppColors.paper,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: selected ? AppColors.brand : AppColors.line,
        ),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: selected ? AppColors.brand : AppColors.muted,
          fontSize: 11,
          fontWeight: selected ? FontWeight.w700 : FontWeight.w600,
        ),
      ),
    ),
  );
}

class _DateTimeTile extends StatelessWidget {
  const _DateTimeTile({
    required this.label,
    required this.value,
    required this.onTap,
  });

  final String label;
  final DateTime value;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Material(
    color: AppColors.paper,
    borderRadius: BorderRadius.circular(10),
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(10),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: AppColors.line),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              label,
              style: const TextStyle(color: AppColors.muted, fontSize: 10.5),
            ),
            const SizedBox(height: 4),
            Row(
              children: [
                Expanded(
                  child: Text(
                    _dateTimeLabel(value),
                    style: const TextStyle(
                      color: AppColors.ink,
                      fontWeight: FontWeight.w700,
                      fontSize: 14,
                    ),
                  ),
                ),
                const Icon(
                  Icons.edit_outlined,
                  size: 14,
                  color: AppColors.brand,
                ),
              ],
            ),
          ],
        ),
      ),
    ),
  );
}

enum _CandidateFilter { all, feasible, indoor, shortlisted }

enum _CandidateSort { original, scoreDesc, costAsc, votesDesc }

class CandidatePage extends StatefulWidget {
  const CandidatePage({
    required this.session,
    required this.onOpenTab,
    super.key,
  });

  final TripSession session;
  final ValueChanged<int> onOpenTab;

  @override
  State<CandidatePage> createState() => _CandidatePageState();
}

class _CandidatePageState extends State<CandidatePage> {
  _CandidateFilter _filter = _CandidateFilter.all;
  _CandidateSort _sort = _CandidateSort.original;
  final Set<String> _expandedIds = {};

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    final allSubmitted = session.allSubmitted;
    final selectedId = session.selectedCandidateId;
    final recommendedId = session.recommendedCandidateId;
    final allowCompromise = session.allCandidatesConflicting;

    var visible = session.candidates.where((candidate) {
      final id = candidate['candidate_id'] as String;
      if (_filter == _CandidateFilter.feasible) {
        return session.checkCandidate(candidate).status ==
            CandidateStatus.feasible;
      }
      if (_filter == _CandidateFilter.indoor) {
        return session.isAllIndoor(candidate);
      }
      if (_filter == _CandidateFilter.shortlisted) {
        return session.organizerShortlistIds.contains(id);
      }
      return true;
    }).toList();

    if (_sort == _CandidateSort.scoreDesc) {
      visible.sort(
        (a, b) => session
            .scoreCandidate(b)
            .totalScore
            .compareTo(session.scoreCandidate(a).totalScore),
      );
    } else if (_sort == _CandidateSort.costAsc) {
      visible.sort(
        (a, b) => session
            .candidateAverageCost(a)
            .compareTo(session.candidateAverageCost(b)),
      );
    } else if (_sort == _CandidateSort.votesDesc) {
      visible.sort((a, b) {
        final voteDiff = session
            .voteCount(b['candidate_id'] as String)
            .compareTo(session.voteCount(a['candidate_id'] as String));
        if (voteDiff != 0) return voteDiff;
        return session
            .scoreCandidate(b)
            .totalScore
            .compareTo(session.scoreCandidate(a).totalScore);
      });
    }

    return _PageFrame(
      children: [
        const _Eyebrow(label: '第三步 · 评分与投票', icon: Icons.alt_route_rounded),
        const SizedBox(height: 8),
        Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            const Expanded(child: Text('周末路线提案', style: _pageTitle)),
            if (session.phase == TripPhase.collecting)
              OutlinedButton.icon(
                onPressed: () => _showCustomProposalSheet(context, session),
                icon: const Icon(Icons.add_rounded, size: 17),
                label: const Text('新建提案'),
                style: OutlinedButton.styleFrom(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 8,
                  ),
                  minimumSize: const Size(0, 36),
                ),
              ),
          ],
        ),
        const SizedBox(height: 4),
        const Text('系统按冲突消减、兴趣契合度与稳健性综合打分，票多者可定案', style: _bodyMuted),
        const SizedBox(height: 14),
        _VoteProgress(session: session),
        const SizedBox(height: 10),
        if (!allSubmitted) ...[
          _InfoBanner(
            icon: Icons.people_outline,
            title: '等大家先填好偏好',
            detail: '目前 ${session.submittedMembers.length}/4 人已提交，切换身份完成剩下的资料。',
            action: '去偏好',
            onAction: () => widget.onOpenTab(1),
          ),
          const SizedBox(height: 10),
        ],
        if (allSubmitted && allowCompromise) ...[
          _InfoBanner(
            icon: Icons.warning_amber_rounded,
            title: '所有方案均存在冲突，已开启妥协协商模式',
            detail: '所有人可查看彼此填报并留言，也可对高分妥协方案投票或由发起人直接选定。',
            action: '去协商留言',
            onAction: () => widget.onOpenTab(0),
            danger: true,
          ),
          const SizedBox(height: 10),
        ],
        _buildToolbar(context, session),
        const SizedBox(height: 12),
        if (visible.isEmpty)
          AppCard(
            child: Column(
              children: [
                const Icon(
                  Icons.filter_alt_off_outlined,
                  size: 28,
                  color: AppColors.muted,
                ),
                const SizedBox(height: 8),
                const Text(
                  '当前筛选条件下暂无匹配路线',
                  style: TextStyle(
                    color: AppColors.ink,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 8),
                TextButton(
                  onPressed: () =>
                      setState(() => _filter = _CandidateFilter.all),
                  child: const Text('查看全部路线'),
                ),
              ],
            ),
          ),
        ...visible.map((candidate) {
          final id = candidate['candidate_id'] as String;
          final check = session.checkCandidate(candidate);
          final score = session.scoreCandidate(candidate);
          final feasible = check.status == CandidateStatus.feasible;
          final selected = selectedId == id;
          final isRecommended = recommendedId == id;
          final shortlisted = session.organizerShortlistIds.contains(id);
          final allIndoor = session.isAllIndoor(candidate);
          final isCustom = candidate['custom'] == true;
          final expanded = _expandedIds.contains(id);
          final costs = Map<String, dynamic>.from(
            candidate['cost_per_member'] as Map,
          );
          final nodes = (candidate['nodes'] as List).cast<Map>();
          final activities = nodes
              .where((node) => node['kind'] == 'activity')
              .map((node) => _placeName(node['place_tag'] as String))
              .join(' · ');
          final interestHits = session.interestMatches(candidate);
          final durationMin = session.candidateDurationMinutes(candidate);

          return Padding(
            padding: const EdgeInsets.only(bottom: 13),
            child: AppCard(
              padding: EdgeInsets.zero,
              borderColor: selected
                  ? AppColors.brand
                  : shortlisted
                  ? AppColors.inkSoft
                  : AppColors.line,
              borderWidth: selected ? 2 : 1,
              child: ClipRRect(
                borderRadius: BorderRadius.circular(13),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      height: 4,
                      color: !feasible
                          ? AppColors.coral
                          : selected
                          ? AppColors.brand
                          : isRecommended
                          ? AppColors.success
                          : AppColors.skyLine,
                    ),
                    Padding(
                      padding: const EdgeInsets.fromLTRB(15, 14, 15, 15),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      candidate['display_name'] as String,
                                      style: const TextStyle(
                                        color: AppColors.ink,
                                        fontSize: 16,
                                        fontWeight: FontWeight.w800,
                                      ),
                                    ),
                                    const SizedBox(height: 6),
                                    Wrap(
                                      spacing: 6,
                                      runSpacing: 4,
                                      children: [
                                        _StatusPill(
                                          label: feasible ? '可行' : '有冲突',
                                          good: feasible,
                                        ),
                                        if (isRecommended)
                                          const AppPill(
                                            label: '综合推荐',
                                            backgroundColor:
                                                AppColors.successSoft,
                                            foregroundColor: AppColors.success,
                                            fontSize: 10,
                                          ),
                                        if (shortlisted)
                                          const AppPill(
                                            label: '房主备选',
                                            backgroundColor:
                                                AppColors.sky,
                                            foregroundColor: AppColors.brand,
                                            fontSize: 10,
                                          ),
                                        if (allIndoor)
                                          const AppPill(
                                            label: '全室内',
                                            backgroundColor: AppColors.paper,
                                            foregroundColor: AppColors.muted,
                                            fontSize: 10,
                                          ),
                                        if (isCustom)
                                          const AppPill(
                                            label: '自定义',
                                            backgroundColor:
                                                AppColors.amberSoft,
                                            foregroundColor: AppColors.amber,
                                            fontSize: 10,
                                          ),
                                      ],
                                    ),
                                  ],
                                ),
                              ),
                              const SizedBox(width: 8),
                              ScoreBadge(score: score.totalScore),
                            ],
                          ),
                          const SizedBox(height: 9),
                          Container(
                            width: double.infinity,
                            padding: const EdgeInsets.symmetric(
                              horizontal: 10,
                              vertical: 7,
                            ),
                            decoration: BoxDecoration(
                              color: AppColors.paper,
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: Text(
                              '冲突消减 ${score.conflictScore}/50 · 相似契合 ${score.similarityScore}/35 · 稳健 ${score.resilienceScore}/15  (${score.summary})',
                              style: const TextStyle(
                                color: AppColors.muted,
                                fontSize: 11,
                              ),
                            ),
                          ),
                          const SizedBox(height: 10),
                          Wrap(
                            spacing: 12,
                            runSpacing: 5,
                            children: [
                              Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  const Icon(
                                    Icons.schedule,
                                    size: 14,
                                    color: AppColors.muted,
                                  ),
                                  const SizedBox(width: 4),
                                  Text(
                                    '${_timeFrom(candidate, 'start')}–${_timeFrom(candidate, 'end')}（${(durationMin / 60).toStringAsFixed(1)}h）',
                                    style: const TextStyle(
                                      color: AppColors.inkSoft,
                                      fontSize: 12,
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                ],
                              ),
                              Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  const Icon(
                                    Icons.directions_transit_outlined,
                                    size: 14,
                                    color: AppColors.muted,
                                  ),
                                  const SizedBox(width: 4),
                                  Text(
                                    _candidateTransports(candidate),
                                    style: const TextStyle(
                                      color: AppColors.muted,
                                      fontSize: 12,
                                    ),
                                  ),
                                ],
                              ),
                            ],
                          ),
                          const SizedBox(height: 6),
                          Text(
                            activities,
                            style: const TextStyle(
                              color: AppColors.ink,
                              fontSize: 12.5,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                          const SizedBox(height: 6),
                          Row(
                            children: [
                              const Icon(
                                Icons.auto_awesome_outlined,
                                size: 14,
                                color: AppColors.amber,
                              ),
                              const SizedBox(width: 5),
                              Expanded(
                                child: Text(
                                  interestHits.isEmpty
                                      ? '偏好匹配待大家提交'
                                      : '偏好命中 · ${interestHits.join('、')}',
                                  style: const TextStyle(
                                    color: AppColors.muted,
                                    fontSize: 11.5,
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                              ),
                              InkWell(
                                onTap: () => setState(() {
                                  if (!_expandedIds.add(id)) {
                                    _expandedIds.remove(id);
                                  }
                                }),
                                borderRadius: BorderRadius.circular(8),
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 6,
                                    vertical: 3,
                                  ),
                                  child: Row(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      Text(
                                        expanded ? '收起节点' : '展开节点',
                                        style: const TextStyle(
                                          color: AppColors.brand,
                                          fontSize: 11,
                                          fontWeight: FontWeight.w700,
                                        ),
                                      ),
                                      Icon(
                                        expanded
                                            ? Icons.expand_less
                                            : Icons.expand_more,
                                        size: 16,
                                        color: AppColors.brand,
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            ],
                          ),
                          if (expanded) ...[
                            const SizedBox(height: 9),
                            _CandidateNodePreview(nodes: nodes),
                          ],
                          const SizedBox(height: 9),
                          Wrap(
                            spacing: 7,
                            runSpacing: 5,
                            children: [
                              for (final member in session.members)
                                _CostLabel(
                                  name: member['display_name'] as String,
                                  cost: costs[member['member_id']] as int,
                                  cap: session
                                      .preference(member['member_id'] as String)
                                      .budgetCap,
                                ),
                            ],
                          ),
                          if (!feasible) ...[
                            const SizedBox(height: 11),
                            Container(
                              width: double.infinity,
                              padding: const EdgeInsets.all(11),
                              decoration: BoxDecoration(
                                color: AppColors.coralSoft,
                                borderRadius: BorderRadius.circular(10),
                                border: Border.all(
                                  color: AppColors.roseLine,
                                ),
                              ),
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  const Icon(
                                    Icons.info_outline,
                                    color: AppColors.coralDark,
                                    size: 16,
                                  ),
                                  const SizedBox(width: 7),
                                  Expanded(
                                    child: Text(
                                      allSubmitted
                                          ? '${check.ruleId ?? ''} · ${check.message}'
                                          : '完成全部成员偏好后会校验这条路线。',
                                      style: const TextStyle(
                                        color: AppColors.coralDark,
                                        fontSize: 12,
                                        height: 1.4,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
                          if (feasible || (allSubmitted && allowCompromise)) ...[
                            const SizedBox(height: 12),
                            Row(
                              children: [
                                ...session.members.map((member) {
                                  final memberId =
                                      member['member_id'] as String;
                                  final voted = session.votes[memberId] == id;
                                  return Padding(
                                    padding: const EdgeInsets.only(right: 3),
                                    child: Tooltip(
                                      message:
                                          '${member['display_name']}${voted ? '已投票' : '未投票'}',
                                      child: AppMemberAvatar(
                                        name: member['display_name'] as String,
                                        color: voted
                                            ? AppColors.avatarColor(memberId)
                                            : AppColors.line,
                                        size: 22,
                                      ),
                                    ),
                                  );
                                }),
                                const SizedBox(width: 4),
                                Expanded(
                                  child: Text(
                                    '${session.voteCount(id)} 票',
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(
                                      color: AppColors.muted,
                                      fontSize: 11.5,
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                ),
                                if (session.isOrganizer &&
                                    session.phase == TripPhase.collecting)
                                  TextButton(
                                    onPressed: () => session.toggleShortlist(id),
                                    style: TextButton.styleFrom(
                                      foregroundColor: AppColors.muted,
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 8,
                                      ),
                                      minimumSize: Size.zero,
                                      tapTargetSize:
                                          MaterialTapTargetSize.shrinkWrap,
                                      visualDensity: VisualDensity.compact,
                                    ),
                                    child: Text(
                                      shortlisted ? '移出备选' : '加备选',
                                      style: const TextStyle(fontSize: 11),
                                    ),
                                  ),
                                TextButton.icon(
                                  onPressed:
                                      !allSubmitted ||
                                          session.phase != TripPhase.collecting
                                      ? null
                                      : () => session.toggleVote(
                                          id,
                                          allowCompromise: allowCompromise,
                                        ),
                                  icon: Icon(
                                    session.hasVotedFor(id)
                                        ? Icons.how_to_vote
                                        : Icons.how_to_vote_outlined,
                                    color: session.hasVotedFor(id)
                                        ? AppColors.brand
                                        : AppColors.ink,
                                    size: 16,
                                  ),
                                  label: Text(
                                    session.hasVotedFor(id) ? '已投' : '投一票',
                                  ),
                                  style: TextButton.styleFrom(
                                    foregroundColor: AppColors.ink,
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 8,
                                    ),
                                    minimumSize: Size.zero,
                                    tapTargetSize:
                                        MaterialTapTargetSize.shrinkWrap,
                                    visualDensity: VisualDensity.compact,
                                  ),
                                ),
                              ],
                            ),
                          ],
                          if (session.phase == TripPhase.confirming &&
                              selected) ...[
                            const Divider(height: 20),
                            Row(
                              children: [
                                const Icon(
                                  Icons.verified_outlined,
                                  size: 17,
                                  color: AppColors.brand,
                                ),
                                const SizedBox(width: 7),
                                Text(
                                  '同一版本 ${session.currentVersion} · ${session.confirmedMembers.length}/4 已确认',
                                  style: const TextStyle(
                                    color: AppColors.brand,
                                    fontSize: 12.5,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 9),
                            ...session.members.map((member) {
                              final memberId = member['member_id'] as String;
                              final confirmed = session.confirmedMembers
                                  .contains(memberId);
                              final records = session.confirmationHistory.where(
                                (item) =>
                                    item.memberId == memberId &&
                                    item.version == session.currentVersion,
                              );
                              return Padding(
                                padding: const EdgeInsets.only(bottom: 5),
                                child: Row(
                                  children: [
                                    AppMemberAvatar(
                                      name: member['display_name'] as String,
                                      color: AppColors.avatarColor(memberId),
                                      size: 24,
                                    ),
                                    const SizedBox(width: 8),
                                    Text(
                                      member['display_name'] as String,
                                      style: const TextStyle(
                                        color: AppColors.ink,
                                        fontSize: 12.5,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                    const Spacer(),
                                    Text(
                                      confirmed && records.isNotEmpty
                                          ? RoomTime.format(
                                              records.last.confirmedAt,
                                            )
                                          : '待确认',
                                      style: TextStyle(
                                        color: confirmed
                                            ? AppColors.success
                                            : AppColors.muted,
                                        fontSize: 11,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                    const SizedBox(width: 4),
                                    Icon(
                                      confirmed
                                          ? Icons.check_circle
                                          : Icons.circle_outlined,
                                      size: 15,
                                      color: confirmed
                                          ? AppColors.success
                                          : AppColors.line,
                                    ),
                                  ],
                                ),
                              );
                            }),
                            const SizedBox(height: 6),
                            if (session.confirmedMembers.contains(
                              session.activeMemberId,
                            ))
                              const _InfoBanner(
                                icon: Icons.check_circle_outline,
                                title: '你已确认这个版本',
                                detail: '切换到其他成员继续确认，四人都确认后可开始行程。',
                              ),
                            if (!session.confirmedMembers.contains(
                              session.activeMemberId,
                            ))
                              PrimaryButton(
                                label: '确认 ${session.currentVersion}',
                                icon: Icons.check_rounded,
                                onPressed: () => session.confirmSelection(),
                              ),
                            if (!session.allConfirmed && session.isOrganizer) ...[
                              const SizedBox(height: 8),
                              OutlinedButton.icon(
                                onPressed: () {
                                  final n = session.confirmAllPending();
                                  if (n > 0) {
                                    _notice(context, '已代其余 $n 位成员确认版本。');
                                  }
                                },
                                icon: const Icon(
                                  Icons.done_all_rounded,
                                  size: 17,
                                ),
                                label: const Text('一键代确认其余成员'),
                              ),
                            ],
                            if (session.allConfirmed && session.isOrganizer) ...[
                              const SizedBox(height: 8),
                              PrimaryButton(
                                label: '四人已确认 · 开始行程',
                                icon: Icons.play_arrow_rounded,
                                onPressed: () {
                                  session.startTrip();
                                  widget.onOpenTab(3);
                                },
                              ),
                            ],
                          ] else if (allSubmitted &&
                              session.isOrganizer &&
                              session.phase != TripPhase.executing &&
                              (feasible || allowCompromise)) ...[
                            const SizedBox(height: 12),
                            PrimaryButton(
                              label: selected
                                  ? '当前选择'
                                  : (feasible ? '选择此路线' : '选择此妥协方案'),
                              icon: selected
                                  ? Icons.check_rounded
                                  : Icons.arrow_forward_rounded,
                              onPressed: selected
                                  ? null
                                  : () {
                                      if (session.selectCandidate(
                                        id,
                                        allowCompromise: allowCompromise,
                                      )) {
                                        _notice(
                                          context,
                                          '已选择「${candidate['display_name']}」，切换成员逐一确认。',
                                        );
                                      }
                                    },
                              compact: true,
                            ),
                          ],
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          );
        }),
        const SizedBox(height: 4),
        const Row(
          children: [
            Icon(Icons.info_outline, size: 14, color: AppColors.muted),
            SizedBox(width: 6),
            Expanded(
              child: Text(
                '时间、费用与天气均为固定模拟数据；评分基于冲突消减、兴趣相似性与稳健度计算。',
                style: TextStyle(
                  color: AppColors.muted,
                  fontSize: 11,
                  height: 1.4,
                ),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildToolbar(BuildContext context, TripSession session) {
    return Wrap(
      spacing: 6,
      runSpacing: 6,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        _QuickPresetChip(
          label: '全部 (${session.candidates.length})',
          selected: _filter == _CandidateFilter.all,
          onTap: () => setState(() => _filter = _CandidateFilter.all),
        ),
        _QuickPresetChip(
          label: '仅看可行 (${session.feasibleCandidateCount})',
          selected: _filter == _CandidateFilter.feasible,
          onTap: () => setState(() => _filter = _CandidateFilter.feasible),
        ),
        _QuickPresetChip(
          label: '全室内',
          selected: _filter == _CandidateFilter.indoor,
          onTap: () => setState(() => _filter = _CandidateFilter.indoor),
        ),
        if (session.organizerShortlistIds.isNotEmpty)
          _QuickPresetChip(
            label: '房主备选 (${session.organizerShortlistIds.length})',
            selected: _filter == _CandidateFilter.shortlisted,
            onTap: () => setState(() => _filter = _CandidateFilter.shortlisted),
          ),
        PopupMenuButton<_CandidateSort>(
          tooltip: '排序方式',
          initialValue: _sort,
          onSelected: (value) => setState(() => _sort = value),
          itemBuilder: (_) => const [
            PopupMenuItem(
              value: _CandidateSort.original,
              child: Text('默认排序'),
            ),
            PopupMenuItem(
              value: _CandidateSort.scoreDesc,
              child: Text('系统评分最高'),
            ),
            PopupMenuItem(
              value: _CandidateSort.costAsc,
              child: Text('人均费用最低'),
            ),
            PopupMenuItem(
              value: _CandidateSort.votesDesc,
              child: Text('投票最多优先'),
            ),
          ],
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: AppColors.line),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(
                  Icons.sort_rounded,
                  size: 14,
                  color: AppColors.brand,
                ),
                const SizedBox(width: 4),
                Text(
                  switch (_sort) {
                    _CandidateSort.original => '默认排序',
                    _CandidateSort.scoreDesc => '系统评分',
                    _CandidateSort.costAsc => '费用最低',
                    _CandidateSort.votesDesc => '票数优先',
                  },
                  style: const TextStyle(
                    color: AppColors.ink,
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
          ),
        ),
        InkWell(
          onTap: () => _showCompareSheet(context, session),
          borderRadius: BorderRadius.circular(8),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
            decoration: BoxDecoration(
              color: AppColors.sky,
              borderRadius: BorderRadius.circular(8),
            ),
            child: const Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  Icons.compare_arrows_rounded,
                  size: 14,
                  color: AppColors.brand,
                ),
                SizedBox(width: 4),
                Text(
                  '路线对比',
                  style: TextStyle(
                    color: AppColors.brand,
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  void _showCompareSheet(BuildContext context, TripSession session) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (context) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(18, 16, 18, 24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Text(
                    '候选路线横向对比',
                    style: TextStyle(
                      color: AppColors.ink,
                      fontSize: 17,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const Spacer(),
                  IconButton(
                    onPressed: () => Navigator.pop(context),
                    icon: const Icon(Icons.close_rounded),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: DataTable(
                  headingRowColor: WidgetStateProperty.all(AppColors.paper),
                  columnSpacing: 16,
                  columns: const [
                    DataColumn(label: Text('路线')),
                    DataColumn(label: Text('评分')),
                    DataColumn(label: Text('可行性')),
                    DataColumn(label: Text('时段')),
                    DataColumn(label: Text('人均费用')),
                    DataColumn(label: Text('票数')),
                  ],
                  rows: session.candidates.map((item) {
                    final id = item['candidate_id'] as String;
                    final check = session.checkCandidate(item);
                    final score = session.scoreCandidate(item);
                    final feasible = check.status == CandidateStatus.feasible;
                    final minYuan = session.candidateMinCost(item) ~/ 100;
                    final maxYuan = session.candidateMaxCost(item) ~/ 100;
                    final costText = minYuan == maxYuan
                        ? '¥$minYuan'
                        : '¥$minYuan–$maxYuan';
                    return DataRow(
                      cells: [
                        DataCell(
                          Text(
                            item['display_name'] as String,
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                        ),
                        DataCell(Text('${score.totalScore}分')),
                        DataCell(
                          _StatusPill(
                            label: feasible ? '可行' : (check.ruleId ?? '冲突'),
                            good: feasible,
                          ),
                        ),
                        DataCell(
                          Text(
                            '${_timeFrom(item, 'start')}–${_timeFrom(item, 'end')}',
                          ),
                        ),
                        DataCell(Text(costText)),
                        DataCell(Text('${session.voteCount(id)}')),
                      ],
                    );
                  }).toList(),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _showCustomProposalSheet(BuildContext context, TripSession session) {
    final nameController = TextEditingController();
    final costController = TextEditingController(text: '65');
    var transport = 'metro';
    var indoor = true;
    final selectedTags = <String>{'gallery'};
    var startHour = 13;
    var startMin = 30;
    var endHour = 16;
    var endMin = 45;

    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetContext) => StatefulBuilder(
        builder: (sheetContext, setSheetState) => Padding(
          padding: EdgeInsets.fromLTRB(
            18,
            18,
            18,
            MediaQuery.viewInsetsOf(sheetContext).bottom + 24,
          ),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text(
                  '新建团队提案路线',
                  style: TextStyle(
                    color: AppColors.ink,
                    fontSize: 17,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 4),
                const Text(
                  '新增后将立即参与四人硬约束校验、系统评分与投票。',
                  style: TextStyle(color: AppColors.muted, fontSize: 12),
                ),
                const SizedBox(height: 14),
                TextField(
                  controller: nameController,
                  decoration: const InputDecoration(
                    labelText: '路线名称',
                    hintText: '例如：省博观展 + 咖啡漫步',
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: costController,
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  decoration: const InputDecoration(
                    labelText: '预估人均费用（元，含交通）',
                  ),
                ),
                const SizedBox(height: 12),
                const Text(
                  '行程时段（11月21日）',
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 6),
                Wrap(
                  spacing: 6,
                  children: [
                    _QuickPresetChip(
                      label: '13:30–16:45',
                      selected: startHour == 13 && endHour == 16,
                      onTap: () => setSheetState(() {
                        startHour = 13;
                        startMin = 30;
                        endHour = 16;
                        endMin = 45;
                      }),
                    ),
                    _QuickPresetChip(
                      label: '14:00–17:00',
                      selected: startHour == 14 && endHour == 17,
                      onTap: () => setSheetState(() {
                        startHour = 14;
                        startMin = 0;
                        endHour = 17;
                        endMin = 0;
                      }),
                    ),
                    _QuickPresetChip(
                      label: '13:30–17:30',
                      selected: startHour == 13 && endHour == 17,
                      onTap: () => setSheetState(() {
                        startHour = 13;
                        startMin = 30;
                        endHour = 17;
                        endMin = 30;
                      }),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                const Text(
                  '主要交通方式',
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 6),
                Wrap(
                  spacing: 6,
                  children: [
                    for (final code in ['metro', 'walk', 'bus', 'taxi'])
                      _QuickPresetChip(
                        label: _transportName(code),
                        selected: transport == code,
                        onTap: () => setSheetState(() => transport = code),
                      ),
                  ],
                ),
                const SizedBox(height: 12),
                const Text(
                  '包含活动类型',
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 6),
                Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  children: [
                    for (final entry in const {
                      'gallery': '室内展览',
                      'museum': '博物馆',
                      'cinema': '电影院',
                      'workshop': '手作工坊',
                      'plaza': '户外广场',
                    }.entries)
                      _QuickPresetChip(
                        label: entry.value,
                        selected: selectedTags.contains(entry.key),
                        onTap: () => setSheetState(() {
                          if (!selectedTags.add(entry.key) &&
                              selectedTags.length > 1) {
                            selectedTags.remove(entry.key);
                          }
                        }),
                      ),
                  ],
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  value: indoor,
                  title: const Text(
                    '全程室内活动（不受雨天影响）',
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                  ),
                  onChanged: (value) => setSheetState(() => indoor = value),
                ),
                const SizedBox(height: 10),
                FilledButton.icon(
                  onPressed: () {
                    final base = RoomTime.toWallTime(
                      session.preference('m01').startAt,
                    );
                    final start = RoomTime.fromWallTime(
                      DateTime.utc(
                        base.year,
                        base.month,
                        base.day,
                        startHour,
                        startMin,
                      ),
                    );
                    final end = RoomTime.fromWallTime(
                      DateTime.utc(
                        base.year,
                        base.month,
                        base.day,
                        endHour,
                        endMin,
                      ),
                    );
                    final costYuan = int.tryParse(costController.text.trim());
                    if (nameController.text.trim().isEmpty ||
                        costYuan == null) {
                      return;
                    }
                    final added = session.addCustomCandidate(
                      name: nameController.text.trim(),
                      start: start,
                      end: end,
                      transport: transport,
                      costYuan: costYuan,
                      placeTags: selectedTags.toList(),
                      indoor: indoor,
                    );
                    if (added) {
                      Navigator.pop(sheetContext);
                      _notice(context, '已添加自定义提案「${nameController.text.trim()}」。');
                    }
                  },
                  icon: const Icon(Icons.check_rounded),
                  label: const Text('添加到候选列表'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _CandidateNodePreview extends StatelessWidget {
  const _CandidateNodePreview({required this.nodes});

  final List<Map> nodes;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(11),
      decoration: BoxDecoration(
        color: AppColors.paper,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: AppColors.line),
      ),
      child: Column(
        children: nodes.map((node) {
          final isTransit = node['kind'] == 'transit';
          final start = _clock(_minute(node['start'] as String));
          final end = _clock(_minute(node['end'] as String));
          final title = isTransit
              ? '${_transportName(node['transport'] as String)}接驳'
              : (node['display_name'] as String? ??
                  _placeName(node['place_tag'] as String? ?? ''));
          final indoor = node['indoor'] == true;
          return Padding(
            padding: const EdgeInsets.symmetric(vertical: 3),
            child: Row(
              children: [
                Icon(
                  isTransit
                      ? Icons.directions_transit_outlined
                      : (indoor
                            ? Icons.home_work_outlined
                            : Icons.park_outlined),
                  size: 14,
                  color: isTransit ? AppColors.muted : AppColors.brand,
                ),
                const SizedBox(width: 7),
                Text(
                  '$start–$end',
                  style: const TextStyle(
                    color: AppColors.muted,
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    title,
                    style: const TextStyle(
                      color: AppColors.ink,
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                if (!isTransit)
                  Text(
                    indoor ? '室内' : '室外',
                    style: TextStyle(
                      color: indoor ? AppColors.success : AppColors.amber,
                      fontSize: 10,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
              ],
            ),
          );
        }).toList(),
      ),
    );
  }
}

class _VoteProgress extends StatelessWidget {
  const _VoteProgress({required this.session});

  final TripSession session;

  @override
  Widget build(BuildContext context) {
    final tally = session.voteTally;
    final leaderName = tally.winnerId == null
        ? null
        : session.candidate(tally.winnerId!)['display_name'] as String;
    final statusText = session.phase == TripPhase.confirming
        ? '路线已选 · 等待成员确认'
        : tally.totalVotes == 0
        ? '每人先投一票，票多者作为最终方案'
        : tally.isTie
        ? '当前平票（${tally.topVotes} 票），请继续投票或由发起人定案'
        : '领先：「$leaderName」（${tally.topVotes} 票）';

    return Container(
      padding: const EdgeInsets.all(13),
      decoration: BoxDecoration(
        color: AppColors.sky,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(
                Icons.how_to_vote_outlined,
                color: AppColors.brand,
                size: 19,
              ),
              const SizedBox(width: 9),
              Expanded(
                child: Text(
                  statusText,
                  style: const TextStyle(
                    color: AppColors.ink,
                    fontSize: 12.5,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              AppPill(
                label: '${session.votes.length}/4 已投',
                backgroundColor: Colors.white,
                foregroundColor: AppColors.brand,
              ),
            ],
          ),
          if (session.phase == TripPhase.collecting &&
              session.allSubmitted &&
              session.isOrganizer &&
              tally.winnerId != null &&
              !tally.isTie) ...[
            const SizedBox(height: 10),
            FilledButton.icon(
              onPressed: () {
                if (session.selectMajorityWinner()) {
                  _notice(context, '已按最高票选定「$leaderName」，请全员确认版本。');
                }
              },
              icon: const Icon(Icons.emoji_events_outlined, size: 17),
              label: Text('按最高票定案：$leaderName（${tally.topVotes} 票）'),
              style: FilledButton.styleFrom(
                minimumSize: const Size(double.infinity, 40),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _CostLabel extends StatelessWidget {
  const _CostLabel({
    required this.name,
    required this.cost,
    required this.cap,
  });

  final String name;
  final int cost;
  final int cap;

  @override
  Widget build(BuildContext context) {
    final over = cost > cap;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
      decoration: BoxDecoration(
        color: over ? AppColors.coralSoft : AppColors.paper,
        borderRadius: BorderRadius.circular(7),
        border: Border.all(
          color: over ? AppColors.roseLine : AppColors.line,
        ),
      ),
      child: Text(
        '$name ¥${cost ~/ 100}${over ? ' (超)' : ''}',
        style: TextStyle(
          color: over ? AppColors.coralDark : AppColors.ink,
          fontSize: 10.5,
          fontWeight: FontWeight.w600,
        ),
      ),
    );
  }
}

class ChangesPage extends StatefulWidget {
  const ChangesPage({required this.session, this.onOpenTab, super.key});

  final TripSession session;
  final ValueChanged<int>? onOpenTab;

  @override
  State<ChangesPage> createState() => _ChangesPageState();
}

class _ChangesPageState extends State<ChangesPage> {
  final _checklistController = TextEditingController();
  EmergencyScenario _selectedScenario = EmergencyScenario.venueClosure;

  @override
  void dispose() {
    _checklistController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    if (session.phase != TripPhase.executing) {
      return _PageFrame(
        children: [
          const _Eyebrow(
            label: '第四步 · 突发预案与变更',
            icon: Icons.cloud_outlined,
          ),
          const SizedBox(height: 8),
          const Text('给计划留一点弹性', style: _pageTitle),
          const SizedBox(height: 4),
          const Text('选定路线并完成四人确认后，可演练降雨、闭馆、交通延误等突发预案。', style: _bodyMuted),
          const SizedBox(height: 20),
          Container(
            constraints: const BoxConstraints(minHeight: 148),
            padding: const EdgeInsets.all(22),
            decoration: BoxDecoration(
              color: AppColors.sky,
              borderRadius: BorderRadius.circular(14),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: const [
                Icon(
                  Icons.umbrella_outlined,
                  color: AppColors.gold,
                  size: 28,
                ),
                SizedBox(height: 18),
                Text(
                  '遇到突发情况，也有局部备选。',
                  style: TextStyle(
                    color: AppColors.ink,
                    fontWeight: FontWeight.w700,
                    fontSize: 18,
                  ),
                ),
                SizedBox(height: 6),
                Text(
                  '支持降雨替换、闭馆换场、交通改乘与晚到顺延',
                  style: TextStyle(color: AppColors.inkSoft, fontSize: 12),
                ),
              ],
            ),
          ),
          const SizedBox(height: 16),
          _InfoBanner(
            icon: Icons.lock_outline,
            title: '变更预览尚未开放',
            detail: session.phase == TripPhase.collecting
                ? '先在候选页选一条可行路线，并让四位成员确认。'
                : '四位成员已确认后，由发起人开始行程。',
            action: widget.onOpenTab == null ? null : '去候选页',
            onAction: widget.onOpenTab == null
                ? null
                : () => widget.onOpenTab!(2),
          ),
        ],
      );
    }

    final preview = session.pendingRain;
    final emgPreview = session.pendingEmergency;
    final updated = session.rainApplied;
    final change = session.changeApplications.isEmpty
        ? null
        : session.changeApplications.last;
    final nodes = emgPreview != null
        ? emgPreview.option.updatedNodes
        : _timelineNodes(session);
    final totalCents = session.activeCosts.values.fold<int>(0, (a, b) => a + b);

    return _PageFrame(
      children: [
        const _Eyebrow(label: '第四步 · 天气与突发变更', icon: Icons.cloud_outlined),
        const SizedBox(height: 8),
        Text(updated ? '雨天预案已更新' : '行程执行与应急预案', style: _pageTitle),
        const SizedBox(height: 4),
        Text(
          '当前行程 ${session.currentVersion} · ${session.selectedCandidateName}',
          style: _bodyMuted,
        ),
        const SizedBox(height: 16),
        AppCard(
          padding: const EdgeInsets.all(14),
          backgroundColor: AppColors.sky,
          borderColor: AppColors.skyLine,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Icon(Icons.cloudy_snowing, color: AppColors.brand, size: 22),
              const SizedBox(width: 11),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '模拟降雨 · ${session.rainWindowLabel}',
                      style: const TextStyle(
                        color: AppColors.ink,
                        fontWeight: FontWeight.w700,
                        fontSize: 13.5,
                      ),
                    ),
                    const SizedBox(height: 3),
                    const Text(
                      '来源：固定演示脚本 · 兰州当地时间',
                      style: TextStyle(color: AppColors.muted, fontSize: 11),
                    ),
                  ],
                ),
              ),
              const _StatusPill(label: '模拟', good: true),
            ],
          ),
        ),
        const SizedBox(height: 16),
        Row(
          children: [
            const Text('行程节点', style: _sectionTitle),
            const Spacer(),
            Text(
              '点击圆点打卡 (${session.checkedInNodeIds.length}/${nodes.length})',
              style: const TextStyle(
                color: AppColors.muted,
                fontSize: 11,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
        ),
        const SizedBox(height: 10),
        ...nodes.map((node) {
          final nodeId = node['node_id'] as String;
          final replaced = nodeId == preview?.affectedNodeId;
          final visible = replaced ? preview!.replacement : node;
          final isTarget =
              nodeId == session.rainTargetNodeId ||
              nodeId == '${session.rainTargetNodeId}-r1' ||
              nodeId.startsWith('${session.rainTargetNodeId}-r');
          final checked = session.checkedInNodeIds.contains(nodeId);
          return _TimelineRow(
            time:
                '${_clock(_minute(node['start'] as String))}–${_clock(_minute(node['end'] as String))}',
            title: visible['kind'] == 'transit'
                ? (nodeId == nodes.first['node_id']
                      ? '校园出发至活动区'
                      : '活动区返校')
                : (visible['display_name'] as String?) ??
                    _placeName(visible['place_tag'] as String? ?? ''),
            detail: replaced
                ? '室内替代 · 预览中'
                : emgPreview != null && nodeId.contains(emgPreview.option.optionId)
                ? '应急替代 · 预览中'
                : isTarget
                ? (updated ? '室外活动已替换' : '室外活动 · 雨窗命中')
                : visible['kind'] == 'transit'
                ? '${_transportName(visible['transport'] as String)}出行'
                : '室内活动',
            active: replaced || (!updated && isTarget),
            done: (updated && isTarget) || checked,
            checked: checked,
            last: nodeId == nodes.last['node_id'],
            onToggleCheck: () => session.toggleNodeCheckIn(nodeId),
          );
        }),
        const SizedBox(height: 12),
        if (preview != null)
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text(
                '选择雨天替代活动',
                style: TextStyle(
                  color: AppColors.ink,
                  fontSize: 13,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: session.rainReplacementOptions.map((option) {
                  final id =
                      option['replacement_id'] as String? ?? 'rain-default';
                  final name =
                      option['display_name'] as String? ??
                      _placeName(
                        option['node'] is Map
                            ? (option['node'] as Map)['place_tag'] as String? ??
                                ''
                            : '室内活动',
                      );
                  return _ChoiceChip(
                    label: name,
                    selected: session.selectedRainReplacementId == id,
                    onTap: () {
                      if (session.previewRain(replacementId: id) == null) {
                        _notice(
                          context,
                          session.rainFeedback ?? '该替代活动暂时无法满足四人约束。',
                        );
                      }
                    },
                  );
                }).toList(),
              ),
              const SizedBox(height: 12),
              _InfoBanner(
                icon: Icons.swap_horiz_rounded,
                title: '只替换受影响的户外活动',
                detail:
                    '${preview.reason}\n预览 ${preview.previewId} · 基线 ${preview.baseVersion}',
              ),
              const SizedBox(height: 11),
              Text(
                '${session.members.map((member) => '${member['display_name']} ¥${(preview.costPerMember[member['member_id']]! / 100).toStringAsFixed(2)}').join(' · ')}\n当前行程仍是 ${session.currentVersion}',
                style: const TextStyle(
                  color: AppColors.inkSoft,
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                ),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 13),
              if (!session.isOrganizer)
                const _InfoBanner(
                  icon: Icons.lock_outline,
                  title: '等待发起人确认',
                  detail: '预览期间仍执行原行程。只有发起人可以应用这次变更。',
                ),
              if (session.isOrganizer) ...[
                PrimaryButton(
                  label: '确认并更新计划',
                  icon: Icons.check_circle_outline,
                  onPressed: () => session.applyRain(),
                ),
                const SizedBox(height: 8),
                OutlinedButton.icon(
                  onPressed: session.cancelRain,
                  icon: const Icon(Icons.close, size: 17),
                  label: const Text('取消，保留原计划'),
                ),
              ],
            ],
          )
        else if (!updated) ...[
          if (session.selectedCandidateId == 'c02')
            const _InfoBanner(
              icon: Icons.check_circle_outline,
              title: '降雨只影响一个户外节点',
              detail: '路线中其余三个节点与费用不会改变。',
            )
          else
            const _InfoBanner(
              icon: Icons.check_circle_outline,
              title: '当前路线不受模拟降雨影响',
              detail: '所有行程节点均可按原计划执行。',
            ),
          const SizedBox(height: 13),
          if (!session.isOrganizer)
            const _InfoBanner(
              icon: Icons.lock_outline,
              title: '仅发起人可触发模拟天气',
              detail: '可切换到甲的身份查看并发起变更预览。',
            ),
          if (session.isOrganizer && session.selectedCandidateId == 'c02')
            PrimaryButton(
              label: '查看室内替代方案',
              icon: Icons.umbrella_outlined,
              onPressed: () {
                if (session.previewRain() == null) {
                  _notice(
                    context,
                    session.rainFeedback ?? '当前方案没有可替换的户外活动。',
                  );
                }
              },
            ),
        ] else ...[
          _InfoBanner(
            icon: Icons.verified_outlined,
            title: '已由发起人确认更新',
            detail: change == null
                ? '只替换了雨窗内的户外活动，其他行程节点与费用保持不变。'
                : '仅替换雨窗内的户外活动；${change.baseVersion} 成员确认留在历史记录。',
          ),
          const SizedBox(height: 12),
          AppCard(
            padding: const EdgeInsets.all(12),
            child: Row(
              children: [
                AppMemberAvatar(
                  name: change == null
                      ? '甲'
                      : session.member(change.actorMemberId)['display_name']
                          as String,
                  color: AppColors.avatarColor(change?.actorMemberId ?? 'm01'),
                  size: 28,
                ),
                const SizedBox(width: 9),
                Expanded(
                  child: Text(
                    change == null
                        ? '甲 · 发起人已确认'
                        : '${session.member(change.actorMemberId)['display_name']} · '
                            '${RoomTime.format(change.confirmedAt)} · ${change.previewId}',
                    style: const TextStyle(
                      color: AppColors.inkSoft,
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                AppPill(
                  label: session.currentVersion,
                  backgroundColor: AppColors.successSoft,
                  foregroundColor: AppColors.success,
                ),
              ],
            ),
          ),
        ],
        const SizedBox(height: 18),
        _EmergencyMatrixCard(
          session: session,
          selectedScenario: _selectedScenario,
          onScenarioChanged: (s) => setState(() => _selectedScenario = s),
        ),
        const SizedBox(height: 16),
        _ExpenseSummaryCard(session: session, totalCents: totalCents),
        const SizedBox(height: 14),
        _ChecklistCard(
          session: session,
          controller: _checklistController,
        ),
        if (session.confirmationHistory.isNotEmpty) ...[
          const SizedBox(height: 18),
          const Text('成员确认记录', style: _sectionTitle),
          const SizedBox(height: 8),
          AppCard(
            padding: const EdgeInsets.all(13),
            child: Column(
              children: session.confirmationHistory
                  .map(
                    (record) => Padding(
                      padding: const EdgeInsets.symmetric(vertical: 4),
                      child: Row(
                        children: [
                          AppMemberAvatar(
                            name:
                                session.member(record.memberId)['display_name']
                                    as String,
                            color: AppColors.avatarColor(record.memberId),
                            size: 22,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              '${session.member(record.memberId)['display_name']} · ${record.version}',
                              style: const TextStyle(
                                color: AppColors.ink,
                                fontSize: 12,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                          Text(
                            RoomTime.format(record.confirmedAt),
                            style: const TextStyle(
                              color: AppColors.muted,
                              fontSize: 11,
                            ),
                          ),
                        ],
                      ),
                    ),
                  )
                  .toList(),
            ),
          ),
        ],
      ],
    );
  }

  List<Map<String, dynamic>> _timelineNodes(TripSession session) {
    if (session.activeNodes.isNotEmpty) return session.activeNodes;
    return (session.candidate('c02')['nodes'] as List)
        .map((item) => Map<String, dynamic>.from(item as Map))
        .toList();
  }
}

class _EmergencyMatrixCard extends StatelessWidget {
  const _EmergencyMatrixCard({
    required this.session,
    required this.selectedScenario,
    required this.onScenarioChanged,
  });

  final TripSession session;
  final EmergencyScenario selectedScenario;
  final ValueChanged<EmergencyScenario> onScenarioChanged;

  @override
  Widget build(BuildContext context) {
    final scenarios = [
      if (session.selectedCandidateId != 'c02') EmergencyScenario.rain,
      EmergencyScenario.venueClosure,
      EmergencyScenario.transitDisruption,
      EmergencyScenario.memberDelay,
    ];
    final current = scenarios.contains(selectedScenario)
        ? selectedScenario
        : scenarios.first;
    final options = session.emergencyOptionsFor(current);
    final preview = session.pendingEmergency;

    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Row(
            children: [
              Icon(
                Icons.health_and_safety_outlined,
                size: 18,
                color: AppColors.brand,
              ),
              SizedBox(width: 7),
              Text(
                '更多突发情况应急预案',
                style: TextStyle(
                  color: AppColors.ink,
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          const Text(
            '遇到闭馆、交通延误或成员晚到时，可随时局部调整节点而不重排整天计划。',
            style: TextStyle(color: AppColors.muted, fontSize: 11.5),
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: scenarios
                .map(
                  (s) => _QuickPresetChip(
                    label: s.title,
                    selected: current == s,
                    onTap: () => onScenarioChanged(s),
                  ),
                )
                .toList(),
          ),
          const SizedBox(height: 10),
          Text(
            current.subtitle,
            style: const TextStyle(color: AppColors.inkSoft, fontSize: 11.5),
          ),
          const SizedBox(height: 8),
          ...options.map((opt) {
            final isPreviewing = preview?.option.optionId == opt.optionId;
            return Container(
              margin: const EdgeInsets.only(bottom: 7),
              padding: const EdgeInsets.all(11),
              decoration: BoxDecoration(
                color: isPreviewing ? AppColors.sky : AppColors.paper,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(
                  color: isPreviewing ? AppColors.brand : AppColors.line,
                ),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Text(
                              opt.title,
                              style: const TextStyle(
                                color: AppColors.ink,
                                fontSize: 12.5,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            const SizedBox(width: 6),
                            Text(
                              opt.costDeltaPerPersonYuan == 0
                                  ? '费用不变'
                                  : opt.costDeltaPerPersonYuan > 0
                                  ? '+¥${opt.costDeltaPerPersonYuan}/人'
                                  : '-¥${-opt.costDeltaPerPersonYuan}/人',
                              style: const TextStyle(
                                color: AppColors.muted,
                                fontSize: 11,
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 3),
                        Text(
                          opt.description,
                          style: const TextStyle(
                            color: AppColors.muted,
                            fontSize: 11,
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (session.isOrganizer)
                    TextButton(
                      onPressed: () => session.previewEmergency(
                        current,
                        optionId: opt.optionId,
                      ),
                      child: Text(isPreviewing ? '预览中' : '预览'),
                    ),
                ],
              ),
            );
          }),
          if (preview != null && session.isOrganizer) ...[
            const SizedBox(height: 6),
            Row(
              children: [
                Expanded(
                  child: FilledButton.icon(
                    onPressed: () {
                      if (session.applyEmergency()) {
                        _notice(
                          context,
                          '已应用应急预案，行程升级至 ${session.currentVersion}。',
                        );
                      }
                    },
                    icon: const Icon(Icons.check_rounded, size: 17),
                    label: const Text('应用应急预案'),
                  ),
                ),
                const SizedBox(width: 8),
                OutlinedButton(
                  onPressed: session.cancelEmergency,
                  child: const Text('取消'),
                ),
              ],
            ),
          ],
          if (session.emergencyAuditLog.isNotEmpty) ...[
            const SizedBox(height: 8),
            ...session.emergencyAuditLog.map(
              (log) => Text(
                '• $log',
                style: const TextStyle(
                  color: AppColors.success,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _ExpenseSummaryCard extends StatelessWidget {
  const _ExpenseSummaryCard({
    required this.session,
    required this.totalCents,
  });

  final TripSession session;
  final int totalCents;

  @override
  Widget build(BuildContext context) {
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(
                Icons.receipt_long_outlined,
                size: 18,
                color: AppColors.brand,
              ),
              const SizedBox(width: 7),
              const Expanded(
                child: Text(
                  '费用分摊与预算结余',
                  style: TextStyle(
                    color: AppColors.ink,
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              AppPill(
                label: '团队合计 ¥${(totalCents / 100).toStringAsFixed(0)}',
                backgroundColor: AppColors.sky,
                foregroundColor: AppColors.brand,
              ),
            ],
          ),
          const SizedBox(height: 12),
          ...session.members.map((member) {
            final id = member['member_id'] as String;
            final cost = session.activeCosts[id] ?? 0;
            final cap = session.preference(id).budgetCap;
            final left = cap - cost;
            return Padding(
              padding: const EdgeInsets.only(bottom: 7),
              child: Row(
                children: [
                  AppMemberAvatar(
                    name: member['display_name'] as String,
                    color: AppColors.avatarColor(id),
                    size: 24,
                  ),
                  const SizedBox(width: 8),
                  Text(
                    member['display_name'] as String,
                    style: const TextStyle(
                      color: AppColors.ink,
                      fontSize: 12.5,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const Spacer(),
                  Text(
                    '实付 ¥${(cost / 100).toStringAsFixed(0)}',
                    style: const TextStyle(
                      color: AppColors.ink,
                      fontSize: 12,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    left >= 0
                        ? '结余 ¥${(left / 100).toStringAsFixed(0)}'
                        : '超支 ¥${((-left) / 100).toStringAsFixed(0)}',
                    style: TextStyle(
                      color: left >= 0
                          ? AppColors.success
                          : AppColors.coralDark,
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ],
              ),
            );
          }),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: () async {
              await Clipboard.setData(
                ClipboardData(text: session.buildShareSummary()),
              );
              if (context.mounted) {
                _notice(context, '已复制行程与费用摘要到剪贴板。');
              }
            },
            icon: const Icon(Icons.copy_all_rounded, size: 17),
            label: const Text('复制行程与费用摘要'),
          ),
        ],
      ),
    );
  }
}

class _ChecklistCard extends StatelessWidget {
  const _ChecklistCard({
    required this.session,
    required this.controller,
  });

  final TripSession session;
  final TextEditingController controller;

  @override
  Widget build(BuildContext context) {
    final doneCount = session.checklist.values.where((v) => v).length;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(
                Icons.checklist_rounded,
                size: 18,
                color: AppColors.brand,
              ),
              const SizedBox(width: 7),
              const Expanded(
                child: Text(
                  '出行准备清单',
                  style: TextStyle(
                    color: AppColors.ink,
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              Text(
                '$doneCount/${session.checklist.length}',
                style: const TextStyle(
                  color: AppColors.brand,
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          ...session.checklist.entries.map(
            (entry) => CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              dense: true,
              controlAffinity: ListTileControlAffinity.leading,
              value: entry.value,
              title: Text(
                entry.key,
                style: TextStyle(
                  fontSize: 12.5,
                  color: entry.value ? AppColors.muted : AppColors.ink,
                  decoration: entry.value ? TextDecoration.lineThrough : null,
                ),
              ),
              onChanged: (_) => session.toggleChecklistItem(entry.key),
            ),
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: controller,
                  decoration: const InputDecoration(
                    hintText: '添加自定义物品（如：相机备用电池）',
                    isDense: true,
                  ),
                  onSubmitted: (value) {
                    session.addChecklistItem(value);
                    controller.clear();
                  },
                ),
              ),
              const SizedBox(width: 8),
              FilledButton(
                onPressed: () {
                  session.addChecklistItem(controller.text);
                  controller.clear();
                },
                style: FilledButton.styleFrom(
                  minimumSize: const Size(56, 44),
                  padding: const EdgeInsets.symmetric(horizontal: 12),
                ),
                child: const Text('添加'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _TimelineRow extends StatelessWidget {
  const _TimelineRow({
    required this.time,
    required this.title,
    required this.detail,
    required this.active,
    required this.done,
    required this.checked,
    required this.last,
    required this.onToggleCheck,
  });

  final String time;
  final String title;
  final String detail;
  final bool active;
  final bool done;
  final bool checked;
  final bool last;
  final VoidCallback onToggleCheck;

  @override
  Widget build(BuildContext context) => IntrinsicHeight(
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SizedBox(
          width: 48,
          child: Padding(
            padding: const EdgeInsets.only(top: 3),
            child: Text(
              time.substring(0, 5),
              style: const TextStyle(
                color: AppColors.muted,
                fontSize: 11.5,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ),
        SizedBox(
          width: 28,
          child: Column(
            children: [
              InkWell(
                onTap: onToggleCheck,
                borderRadius: BorderRadius.circular(12),
                child: Container(
                  width: 18,
                  height: 18,
                  decoration: BoxDecoration(
                    color: done
                        ? AppColors.success
                        : active
                        ? AppColors.coral
                        : AppColors.brand,
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: active && !done
                          ? AppColors.roseLine
                          : Colors.white,
                      width: 2,
                    ),
                  ),
                  child: checked
                      ? const Icon(Icons.check, size: 11, color: Colors.white)
                      : null,
                ),
              ),
              if (!last)
                Expanded(
                  child: Container(width: 2, color: AppColors.line),
                ),
            ],
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Padding(
            padding: const EdgeInsets.only(bottom: 14),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(
                  color: active ? AppColors.roseLine : AppColors.line,
                ),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          title,
                          style: TextStyle(
                            color: active ? AppColors.ink : AppColors.brand,
                            fontSize: 13.5,
                            fontWeight: FontWeight.w700,
                            decoration: checked
                                ? TextDecoration.lineThrough
                                : null,
                          ),
                        ),
                      ),
                      Text(
                        time,
                        style: const TextStyle(
                          color: AppColors.muted,
                          fontSize: 10.5,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 3),
                  Text(
                    checked ? '$detail · 已打卡' : detail,
                    style: TextStyle(
                      color: active ? AppColors.coralDark : AppColors.muted,
                      fontSize: 11.5,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ],
    ),
  );
}

class FieldSection extends StatelessWidget {
  const FieldSection({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.child,
    this.trailing,
    super.key,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final Widget child;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) => AppCard(
    padding: const EdgeInsets.fromLTRB(15, 14, 15, 14),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Container(
              width: 32,
              height: 32,
              decoration: BoxDecoration(
                color: AppColors.sky,
                borderRadius: BorderRadius.circular(8),
              ),
              child: Icon(icon, color: AppColors.brand, size: 17),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: const TextStyle(
                      color: AppColors.ink,
                      fontSize: 13.5,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    subtitle,
                    style: const TextStyle(
                      color: AppColors.muted,
                      fontSize: 10.5,
                    ),
                  ),
                ],
              ),
            ),
            if (trailing != null) trailing!,
          ],
        ),
        const SizedBox(height: 12),
        child,
      ],
    ),
  );
}

class _ChoiceChip extends StatelessWidget {
  const _ChoiceChip({
    required this.label,
    required this.selected,
    required this.onTap,
    this.icon,
    this.danger = false,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;
  final IconData? icon;
  final bool danger;

  @override
  Widget build(BuildContext context) {
    final active = danger ? AppColors.coralSoft : AppColors.accentSoft;
    return FilterChip(
      avatar: icon == null
          ? null
          : Icon(
              icon,
              size: 15,
              color: selected && danger ? AppColors.coralDark : AppColors.brand,
            ),
      label: Text(label),
      selected: selected,
      onSelected: (_) => onTap(),
      showCheckmark: icon == null && selected,
      checkmarkColor: danger ? AppColors.coralDark : AppColors.brand,
      selectedColor: active,
      backgroundColor: AppColors.paper,
      side: BorderSide(
        color: selected
            ? (danger ? AppColors.roseLine : AppColors.brand)
            : AppColors.line,
      ),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
      labelStyle: TextStyle(
        color: selected && danger ? AppColors.coralDark : AppColors.ink,
        fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
        fontSize: 12,
      ),
      visualDensity: VisualDensity.compact,
      padding: const EdgeInsets.symmetric(horizontal: 4),
    );
  }
}

class SectionHeading extends StatelessWidget {
  const SectionHeading({
    required this.title,
    required this.action,
    this.onAction,
    super.key,
  });

  final String title;
  final String? action;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Text(title, style: _sectionTitle),
      const Spacer(),
      if (action != null)
        TextButton(
          onPressed: onAction,
          style: TextButton.styleFrom(
            foregroundColor: AppColors.brand,
            visualDensity: VisualDensity.compact,
          ),
          child: Row(
            children: [
              Text(
                action!,
                style: const TextStyle(
                  fontSize: 11.5,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(width: 3),
              const Icon(Icons.arrow_forward, size: 13),
            ],
          ),
        ),
    ],
  );
}

class _PlanMetric extends StatelessWidget {
  const _PlanMetric({
    required this.value,
    required this.label,
    required this.icon,
    this.alert = false,
  });

  final String value;
  final String label;
  final IconData icon;
  final bool alert;

  @override
  Widget build(BuildContext context) => Expanded(
    child: AppCard(
      padding: const EdgeInsets.all(11),
      radius: 12,
      backgroundColor: alert ? AppColors.coralSoft : Colors.white,
      borderColor: alert ? AppColors.roseLine : AppColors.line,
      child: SizedBox(
        height: 64,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              icon,
              size: 16,
              color: alert ? AppColors.coralDark : AppColors.brand,
            ),
            const Spacer(),
            Text(
              value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                color: alert ? AppColors.coralDark : AppColors.ink,
                fontWeight: FontWeight.w800,
                fontSize: 12.5,
              ),
            ),
            const SizedBox(height: 2),
            Text(
              label,
              style: const TextStyle(color: AppColors.muted, fontSize: 10),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
      ),
    ),
  );
}

class _Eyebrow extends StatelessWidget {
  const _Eyebrow({required this.label, required this.icon});

  final String label;
  final IconData icon;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Icon(icon, color: AppColors.brand, size: 14),
      const SizedBox(width: 6),
      Text(
        label,
        style: const TextStyle(
          color: AppColors.brand,
          fontWeight: FontWeight.w700,
          fontSize: 11.5,
        ),
      ),
    ],
  );
}

class _InfoBanner extends StatelessWidget {
  const _InfoBanner({
    required this.icon,
    required this.title,
    required this.detail,
    this.action,
    this.onAction,
    this.danger = false,
  });

  final IconData icon;
  final String title;
  final String detail;
  final String? action;
  final VoidCallback? onAction;
  final bool danger;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      color: danger ? AppColors.coralSoft : AppColors.sky,
      borderRadius: BorderRadius.circular(10),
      border: danger ? Border.all(color: AppColors.roseLine) : null,
    ),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(
          icon,
          color: danger ? AppColors.coralDark : AppColors.brand,
          size: 18,
        ),
        const SizedBox(width: 9),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                title,
                style: TextStyle(
                  color: danger ? AppColors.coralDark : AppColors.ink,
                  fontSize: 12.5,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 3),
              Text(
                detail,
                style: TextStyle(
                  color: danger ? AppColors.coralDark : AppColors.inkSoft,
                  fontSize: 11.5,
                  height: 1.4,
                ),
              ),
            ],
          ),
        ),
        if (action != null)
          TextButton(
            onPressed: onAction,
            style: TextButton.styleFrom(
              foregroundColor: danger ? AppColors.coralDark : AppColors.brand,
              visualDensity: VisualDensity.compact,
            ),
            child: Text(
              action!,
              style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700),
            ),
          ),
      ],
    ),
  );
}

class _StatusPill extends StatelessWidget {
  const _StatusPill({required this.label, required this.good});

  final String label;
  final bool good;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
    decoration: BoxDecoration(
      color: good ? AppColors.successSoft : AppColors.coralSoft,
      borderRadius: BorderRadius.circular(6),
    ),
    child: Text(
      label,
      style: TextStyle(
        color: good ? AppColors.success : AppColors.coralDark,
        fontSize: 10.5,
        fontWeight: FontWeight.w700,
      ),
    ),
  );
}

class PrimaryButton extends StatelessWidget {
  const PrimaryButton({
    required this.label,
    required this.icon,
    required this.onPressed,
    this.compact = false,
    super.key,
  });

  final String label;
  final IconData icon;
  final VoidCallback? onPressed;
  final bool compact;

  @override
  Widget build(BuildContext context) => SizedBox(
    width: double.infinity,
    height: compact ? 41 : 47,
    child: FilledButton.icon(
      onPressed: onPressed,
      icon: Icon(icon, size: compact ? 17 : 19),
      label: Text(
        label,
        style: TextStyle(
          fontSize: compact ? 12.5 : 14,
          fontWeight: FontWeight.w600,
        ),
      ),
    ),
  );
}

class _PageFrame extends StatelessWidget {
  const _PageFrame({required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.sizeOf(context).width;
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 640),
        child: SingleChildScrollView(
          padding: EdgeInsets.fromLTRB(
            width < 400 ? 16 : 24,
            14,
            width < 400 ? 16 : 24,
            28,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: children,
          ),
        ),
      ),
    );
  }
}

const _pageTitle = TextStyle(
  color: AppColors.ink,
  fontWeight: FontWeight.w800,
  fontSize: 24,
  height: 1.2,
);
const _sectionTitle = TextStyle(
  color: AppColors.ink,
  fontWeight: FontWeight.w700,
  fontSize: 15,
);
const _bodyMuted = TextStyle(
  color: AppColors.muted,
  fontSize: 12.5,
  height: 1.45,
);

String _preferenceSummary(TripSession session, String id) {
  final pref = session.preference(id);
  return '${_dateTimeLabel(pref.startAt)} 起 · 预算 ¥${pref.budgetCap ~/ 100} · ${pref.transport.map((value) => _transportName(value, pref)).join('、')}';
}

String _interestLabel(String code) => switch (code) {
  'movie' => '看电影',
  'shopping' => '逛街',
  'photo' => '摄影',
  'outdoor' => '户外',
  'exhibition' => '展览',
  'museum' => '博物馆',
  'craft' => '手作',
  _ => code,
};

String _transportName(String value, [MemberPreferences? pref]) =>
    switch (value) {
      'metro' => '地铁',
      'bus' => '公交',
      'walk' => '步行',
      'taxi' => '打车',
      'bicycle' => '自行车',
      'other' =>
        pref != null && pref.customTransport.trim().isNotEmpty
            ? pref.customTransport.trim()
            : '其他',
      _ => value,
    };

String _placeName(String tag) => switch (tag) {
  'photo_studio' => '摄影体验馆',
  'plaza' => '户外广场拍照',
  'gallery' => '室内展览',
  'gallery_indoor' => '室内摄影展厅',
  'cinema' => '电影院',
  'movie' => '电影院',
  'shopping' => '逛街',
  'mall' => '商场',
  'museum' => '室内博物馆',
  'workshop' => '手作工坊',
  'yellow_river' => '黄河边',
  _ => tag,
};

String _timeFrom(Map<String, dynamic> candidate, String key) {
  final window = Map<String, dynamic>.from(candidate['window'] as Map);
  final wall = RoomTime.toWallTime(RoomTime.parse(window[key] as String));
  return _clock(wall.hour * 60 + wall.minute);
}

String _candidateTransports(Map<String, dynamic> candidate) {
  final values = <String>{};
  for (final node in (candidate['nodes'] as List)) {
    if (node is Map && node['kind'] == 'transit') {
      values.add(TransportCodes.normalize(node['transport'] as String));
    }
  }
  return values.map(_transportName).join(' · ');
}

String _dateTimeLabel(DateTime value) => RoomTime.format(value);

int _minute(String iso) {
  final wall = RoomTime.toWallTime(RoomTime.parse(iso));
  return wall.hour * 60 + wall.minute;
}

String _clock(int minute) =>
    '${(minute ~/ 60).toString().padLeft(2, '0')}:${(minute % 60).toString().padLeft(2, '0')}';

void _notice(BuildContext context, String message) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(message)));
}
