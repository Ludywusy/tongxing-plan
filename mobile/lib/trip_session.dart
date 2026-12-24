import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'plan_scoring.dart';
import 'room_time.dart';
import 'transport_codes.dart';

export 'plan_scoring.dart';

enum TripPhase { collecting, confirming, executing }

enum CandidateStatus { feasible, infeasible, incomplete }

class MemberPreferences {
  MemberPreferences({
    required this.budgetCap,
    required this.startAt,
    required this.endAt,
    required this.transport,
    required this.interests,
    required this.taboos,
    this.walkTolerance = 3000,
    this.customTransport = '',
  });

  int budgetCap;
  DateTime startAt;
  DateTime endAt;
  final Set<String> transport;
  final Set<String> interests;
  final Set<String> taboos;
  int walkTolerance;
  String customTransport;

  int get startMinute {
    final wall = RoomTime.toWallTime(startAt);
    return wall.hour * 60 + wall.minute;
  }

  int get endMinute {
    final wall = RoomTime.toWallTime(endAt);
    return wall.hour * 60 + wall.minute;
  }

  set startMinute(int value) {
    final wall = RoomTime.toWallTime(startAt);
    startAt = RoomTime.fromWallTime(
      DateTime.utc(wall.year, wall.month, wall.day, value ~/ 60, value % 60),
    );
  }

  set endMinute(int value) {
    final wall = RoomTime.toWallTime(endAt);
    endAt = RoomTime.fromWallTime(
      DateTime.utc(wall.year, wall.month, wall.day, value ~/ 60, value % 60),
    );
  }

  factory MemberPreferences.fromJson(Map<String, dynamic> member) {
    final window = (member['available_windows'] as List).first as Map;
    return MemberPreferences(
      budgetCap: member['budget_cap'] as int,
      startAt: RoomTime.parse(window['start'] as String),
      endAt: RoomTime.parse(window['end'] as String),
      transport: TransportCodes.normalizeAll(
        (member['allowed_transport'] as List).cast<String>(),
      ).toSet(),
      interests: Set<String>.from(member['interest_tags'] as List? ?? const []),
      taboos: Set<String>.from(member['taboo_tags'] as List? ?? const []),
      walkTolerance: member['walk_tolerance'] as int? ?? 3000,
      customTransport: member['custom_transport'] as String? ?? '',
    );
  }
}

class CandidateCheck {
  const CandidateCheck(this.status, this.message, {this.memberId, this.ruleId});

  final CandidateStatus status;
  final String message;
  final String? memberId;
  final String? ruleId;
}

class RainPreview {
  const RainPreview({
    required this.previewId,
    required this.baseVersion,
    required this.createdAt,
    required this.affectedNodeId,
    required this.replacementId,
    required this.replacement,
    required this.costPerMember,
    required this.reason,
  });

  final String previewId;
  final String baseVersion;
  final DateTime createdAt;
  final String affectedNodeId;
  final String replacementId;
  final Map<String, dynamic> replacement;
  final Map<String, int> costPerMember;
  final String reason;
}

class PlanConfirmation {
  const PlanConfirmation({
    required this.memberId,
    required this.version,
    required this.confirmedAt,
  });

  final String memberId;
  final String version;
  final DateTime confirmedAt;
}

class ChangeApplication {
  const ChangeApplication({
    required this.actorMemberId,
    required this.baseVersion,
    required this.version,
    required this.previewId,
    required this.confirmedAt,
  });

  final String actorMemberId;
  final String baseVersion;
  final String version;
  final String previewId;
  final DateTime confirmedAt;
}

class TripSession extends ChangeNotifier {
  TripSession._(Map<String, dynamic> sourceFixture)
    : fixture = Map<String, dynamic>.from(
        jsonDecode(jsonEncode(sourceFixture)) as Map,
      ) {
    _initializeFromFixture();
  }

  void _initializeFromFixture() {
    members = _maps(fixture['members']);
    candidates = _maps(fixture['candidates']);
    preferences.clear();
    submittedMembers.clear();
    votes.clear();
    confirmedMembers.clear();
    confirmationHistory.clear();
    changeApplications.clear();
    checkedInNodeIds.clear();
    organizerShortlistIds.clear();
    messages.clear();
    emergencyAuditLog.clear();

    activeMemberId = members.first['member_id'] as String;
    for (final member in members) {
      final id = member['member_id'] as String;
      preferences[id] = MemberPreferences.fromJson(member);
    }

    final selected = candidates.firstWhere(
      (candidate) => candidate['candidate_id'] == 'c02',
      orElse: () => candidates.first,
    );
    final rain = selected['nodes'] as List;
    final outdoor = rain.firstWhere(
      (node) => node['kind'] == 'activity' && node['indoor'] == false,
      orElse: () => <String, dynamic>{},
    );
    rainTargetNodeId = outdoor['node_id'] as String?;

    selectedCandidateId = null;
    phase = TripPhase.collecting;
    planVersion = 0;
    rainApplied = false;
    rainFeedback = null;
    pendingRain = null;
    selectedRainReplacementId = null;
    pendingEmergency = null;
    activeNodes = [];
    activeCosts = {};
    _previewSequence = 0;

    checklist
      ..clear()
      ..addAll({
        '地铁/公交乘车码': false,
        '学生证或展馆预约凭证': false,
        '充电宝与数据线': false,
        '晴雨伞/防风外套': false,
        '饮用水与纸巾': false,
      });
  }

  final Map<String, dynamic> fixture;
  List<Map<String, dynamic>> members = [];
  List<Map<String, dynamic>> candidates = [];
  final Map<String, MemberPreferences> preferences = {};
  final Set<String> submittedMembers = {};
  final Map<String, String> votes = {};
  final Set<String> confirmedMembers = {};
  final List<PlanConfirmation> confirmationHistory = [];
  final List<ChangeApplication> changeApplications = [];
  final Set<String> checkedInNodeIds = {};
  final Map<String, bool> checklist = {};
  final Set<String> organizerShortlistIds = {};
  final List<NegotiationMessage> messages = [];
  final List<String> emergencyAuditLog = [];
  String activeMemberId = '';
  String? selectedCandidateId;
  String? rainTargetNodeId;
  TripPhase phase = TripPhase.collecting;
  int planVersion = 0;
  bool rainApplied = false;
  String? rainFeedback;
  RainPreview? pendingRain;
  String? selectedRainReplacementId;
  EmergencyPreview? pendingEmergency;
  List<Map<String, dynamic>> activeNodes = [];
  Map<String, int> activeCosts = {};
  int _previewSequence = 0;

  static Future<TripSession> fromAsset({
    String assetPath = 'assets/demo-trip.json',
  }) async {
    final json = await rootBundle.loadString(assetPath);
    return TripSession._(Map<String, dynamic>.from(jsonDecode(json) as Map));
  }

  static TripSession fromJson(Map<String, dynamic> fixture) =>
      TripSession._(Map<String, dynamic>.from(fixture));

  Map<String, dynamic> get activeMember => member(activeMemberId);
  bool get isOrganizer => activeMemberId == 'm01';
  bool get allSubmitted => submittedMembers.length == members.length;
  bool get allConfirmed => confirmedMembers.length == members.length;
  String get currentVersion => 'v$planVersion';
  String? get selectedCandidateName {
    if (selectedCandidateId == null) return null;
    return candidate(selectedCandidateId!)['display_name'] as String;
  }

  Map<String, dynamic> get rainEvent =>
      Map<String, dynamic>.from(fixture['rain_event'] as Map);
  Map<String, dynamic> get rainReplacement =>
      Map<String, dynamic>.from(fixture['rain_replacement'] as Map);
  List<Map<String, dynamic>> get rainReplacementOptions {
    final options = fixture['rain_replacement_options'];
    if (options is List && options.isNotEmpty) {
      return options
          .map((item) => Map<String, dynamic>.from(item as Map))
          .toList();
    }
    return [rainReplacement];
  }

  String get rainWindowLabel {
    final window = Map<String, dynamic>.from(rainEvent['window'] as Map);
    return '${_roomClock(window['start'] as String)}–${_roomClock(window['end'] as String)}';
  }

  String get originName =>
      (fixture['origin'] as Map?)?['name'] as String? ?? '兰州大学城关校区';

  DateTime? get commonWindowStart {
    if (members.isEmpty) return null;
    var start = preference(members.first['member_id'] as String).startAt;
    for (final person in members.skip(1)) {
      final candidate = preference(person['member_id'] as String).startAt;
      if (candidate.isAfter(start)) start = candidate;
    }
    return start;
  }

  DateTime? get commonWindowEnd {
    if (members.isEmpty) return null;
    var end = preference(members.first['member_id'] as String).endAt;
    for (final person in members.skip(1)) {
      final candidate = preference(person['member_id'] as String).endAt;
      if (candidate.isBefore(end)) end = candidate;
    }
    return end;
  }

  bool get hasCommonWindow {
    final start = commonWindowStart;
    final end = commonWindowEnd;
    return start != null && end != null && end.isAfter(start);
  }

  String get commonWindowLabel {
    if (!hasCommonWindow) return '暂无交集';
    final s = RoomTime.toWallTime(commonWindowStart!);
    final e = RoomTime.toWallTime(commonWindowEnd!);
    if (s.year == e.year && s.month == e.month && s.day == e.day) {
      final sm =
          '${s.hour.toString().padLeft(2, '0')}:${s.minute.toString().padLeft(2, '0')}';
      final em =
          '${e.hour.toString().padLeft(2, '0')}:${e.minute.toString().padLeft(2, '0')}';
      return '$sm–$em';
    }
    return '${RoomTime.format(commonWindowStart!)}–${RoomTime.format(commonWindowEnd!)}';
  }

  List<String> get commonTransports {
    if (members.isEmpty) return const [];
    var shared = Set<String>.from(
      preference(members.first['member_id'] as String).transport,
    );
    for (final person in members.skip(1)) {
      shared = shared.intersection(
        preference(person['member_id'] as String).transport,
      );
    }
    return shared.toList();
  }

  int get minimumBudgetCap {
    if (members.isEmpty) return 0;
    var minCap = preference(members.first['member_id'] as String).budgetCap;
    for (final person in members.skip(1)) {
      final cap = preference(person['member_id'] as String).budgetCap;
      if (cap < minCap) minCap = cap;
    }
    return minCap;
  }

  int get feasibleCandidateCount => candidates
      .where((item) => checkCandidate(item).status == CandidateStatus.feasible)
      .length;

  bool get allCandidatesConflicting =>
      candidates.isNotEmpty && feasibleCandidateCount == 0;

  int candidateMinCost(Map<String, dynamic> item) {
    final costs = (item['cost_per_member'] as Map).values.cast<int>();
    if (costs.isEmpty) return 0;
    return costs.reduce((a, b) => a < b ? a : b);
  }

  int candidateMaxCost(Map<String, dynamic> item) {
    final costs = (item['cost_per_member'] as Map).values.cast<int>();
    if (costs.isEmpty) return 0;
    return costs.reduce((a, b) => a > b ? a : b);
  }

  int candidateAverageCost(Map<String, dynamic> item) {
    final costs = (item['cost_per_member'] as Map).values.cast<int>().toList();
    if (costs.isEmpty) return 0;
    return costs.reduce((a, b) => a + b) ~/ costs.length;
  }

  int? get lowestFeasibleCost {
    final feasible = candidates
        .where((item) => checkCandidate(item).status == CandidateStatus.feasible)
        .toList();
    if (feasible.isEmpty) return null;
    return feasible.map(candidateMinCost).reduce((a, b) => a < b ? a : b);
  }

  String? get recommendedCandidateId {
    final pool = candidates.toList();
    if (pool.isEmpty) return null;
    final feasible = pool
        .where((item) => checkCandidate(item).status == CandidateStatus.feasible)
        .toList();
    final target = feasible.isNotEmpty ? feasible : pool;
    target.sort((a, b) {
      final scoreDiff =
          scoreCandidate(b).totalScore.compareTo(scoreCandidate(a).totalScore);
      if (scoreDiff != 0) return scoreDiff;
      return candidateAverageCost(a).compareTo(candidateAverageCost(b));
    });
    return target.first['candidate_id'] as String;
  }

  CandidateScore scoreCandidate(Map<String, dynamic> item) {
    final views = members.map((m) {
      final id = m['member_id'] as String;
      final pref = preference(id);
      return MemberPreferenceView(
        memberId: id,
        displayName: m['display_name'] as String,
        budgetCap: pref.budgetCap,
        startAt: pref.startAt,
        endAt: pref.endAt,
        transport: pref.transport,
        interests: pref.interests,
        taboos: pref.taboos,
        walkTolerance: pref.walkTolerance,
        customTransport: pref.customTransport,
      );
    }).toList();
    return PlanScoring.scoreOfflineCandidate(candidate: item, members: views);
  }

  VoteTally get voteTally {
    final counts = <String, int>{};
    for (final c in candidates) {
      final id = c['candidate_id'] as String;
      counts[id] = voteCount(id);
    }
    return PlanScoring.tallyVotes(counts);
  }

  List<String> conflictDiagnostics() {
    final diagnostics = <String>[];
    if (!hasCommonWindow) {
      final latestStart = members
          .map((m) => (m, preference(m['member_id'] as String).startAt))
          .reduce((a, b) => a.$2.isAfter(b.$2) ? a : b);
      final earliestEnd = members
          .map((m) => (m, preference(m['member_id'] as String).endAt))
          .reduce((a, b) => a.$2.isBefore(b.$2) ? a : b);
      diagnostics.add(
        '时间无交集：${latestStart.$1['display_name']}最早 ${RoomTime.format(latestStart.$2)} 出发，'
        '而${earliestEnd.$1['display_name']}最晚 ${RoomTime.format(earliestEnd.$2)} 需返程。',
      );
    }
    if (commonTransports.isEmpty) {
      diagnostics.add('交通方式无交集：每位成员可接受的出行方式没有共同项，建议协调改乘地铁或打车拼车。');
    }
    if (allCandidatesConflicting && candidates.isNotEmpty) {
      final sorted = [...candidates]
        ..sort(
          (a, b) => scoreCandidate(b).totalScore.compareTo(
            scoreCandidate(a).totalScore,
          ),
        );
      final best = sorted.first;
      final bestScore = scoreCandidate(best);
      final detail = bestScore.conflicts
          .map((c) => '${c.memberName}${c.message}')
          .join('、');
      diagnostics.add(
        '全部候选存在冲突，最接近共识的是「${best['display_name']}」（${bestScore.totalScore}分）：$detail。',
      );
    }
    return diagnostics;
  }

  bool isAllIndoor(Map<String, dynamic> item) {
    final activities = _maps(item['nodes'])
        .where((node) => node['kind'] == 'activity')
        .toList();
    if (activities.isEmpty) return false;
    return activities.every((node) => node['indoor'] == true);
  }

  int candidateDurationMinutes(Map<String, dynamic> item) {
    final window = Map<String, dynamic>.from(item['window'] as Map);
    final start = RoomTime.parse(window['start'] as String);
    final end = RoomTime.parse(window['end'] as String);
    return end.difference(start).inMinutes;
  }

  Map<String, dynamic> member(String id) =>
      members.firstWhere((item) => item['member_id'] == id);

  Map<String, dynamic> candidate(String id) =>
      candidates.firstWhere((item) => item['candidate_id'] == id);

  MemberPreferences preference(String id) => preferences[id]!;

  void setActiveMember(String id) {
    activeMemberId = id;
    notifyListeners();
  }

  void addMessage(String content, {String topic = '方案协商'}) {
    final trimmed = content.trim();
    if (trimmed.isEmpty) return;
    final m = activeMember;
    messages.add(
      NegotiationMessage(
        id: 'msg-${DateTime.now().microsecondsSinceEpoch}-${messages.length}',
        memberId: activeMemberId,
        authorName: m['display_name'] as String,
        role: isOrganizer ? 'organizer' : 'member',
        topic: topic,
        content: trimmed,
        createdAt: DateTime.now().toUtc(),
      ),
    );
    notifyListeners();
  }

  void toggleShortlist(String candidateId) {
    if (!isOrganizer || phase != TripPhase.collecting) return;
    if (!organizerShortlistIds.add(candidateId)) {
      organizerShortlistIds.remove(candidateId);
    }
    notifyListeners();
  }

  void updateBudget(String memberId, int value) {
    if (phase != TripPhase.collecting) return;
    preferences[memberId]!.budgetCap = value;
    _markDraft(memberId);
  }

  void updateWalkTolerance(String memberId, int meters) {
    if (phase != TripPhase.collecting) return;
    preferences[memberId]!.walkTolerance = meters;
    _markDraft(memberId);
  }

  void updateWindow(
    String memberId, {
    DateTime? startAt,
    DateTime? endAt,
    int? start,
    int? end,
  }) {
    if (phase != TripPhase.collecting) return;
    final pref = preference(memberId);
    if (startAt != null) {
      pref.startAt = startAt;
    } else if (start != null) {
      pref.startMinute = start;
    }
    if (endAt != null) {
      pref.endAt = endAt;
    } else if (end != null) {
      pref.endMinute = end;
    }
    _markDraft(memberId);
  }

  void updateCustomTransport(String memberId, String value) {
    if (phase != TripPhase.collecting) return;
    preference(memberId).customTransport = value;
    _markDraft(memberId);
  }

  void toggleTransport(String memberId, String value) {
    if (phase != TripPhase.collecting) return;
    final choices = preference(memberId).transport;
    if (!choices.add(value)) choices.remove(value);
    _markDraft(memberId);
  }

  void toggleInterest(String memberId, String value) {
    if (phase != TripPhase.collecting) return;
    final choices = preference(memberId).interests;
    if (!choices.add(value)) choices.remove(value);
    _markDraft(memberId);
  }

  void toggleTaboo(String memberId, String value) {
    if (phase != TripPhase.collecting) return;
    final choices = preference(memberId).taboos;
    if (!choices.add(value)) choices.remove(value);
    _markDraft(memberId);
  }

  void _markDraft(String memberId) {
    submittedMembers.remove(memberId);
    votes.clear();
    notifyListeners();
  }

  bool _isPreferenceValid(MemberPreferences pref) =>
      pref.endAt.isAfter(pref.startAt) &&
      pref.transport.isNotEmpty &&
      (!pref.transport.contains('other') ||
          pref.customTransport.trim().isNotEmpty);

  bool submitPreferences() {
    final pref = preference(activeMemberId);
    if (phase != TripPhase.collecting || !_isPreferenceValid(pref)) {
      return false;
    }
    submittedMembers.add(activeMemberId);
    notifyListeners();
    return true;
  }

  int submitAllPending() {
    if (phase != TripPhase.collecting) return 0;
    var count = 0;
    for (final person in members) {
      final id = person['member_id'] as String;
      if (submittedMembers.contains(id)) continue;
      if (_isPreferenceValid(preference(id))) {
        submittedMembers.add(id);
        count++;
      }
    }
    if (count > 0) notifyListeners();
    return count;
  }

  void reopenPreferences() {
    if (!isOrganizer || phase != TripPhase.confirming) return;
    phase = TripPhase.collecting;
    selectedCandidateId = null;
    confirmedMembers.clear();
    votes.clear();
    notifyListeners();
  }

  bool addCustomCandidate({
    required String name,
    required DateTime start,
    required DateTime end,
    required String transport,
    required int costYuan,
    required List<String> placeTags,
    required bool indoor,
  }) {
    if (phase != TripPhase.collecting) return false;
    final trimmedName = name.trim();
    if (trimmedName.isEmpty ||
        !end.isAfter(start) ||
        costYuan < 0 ||
        placeTags.isEmpty) {
      return false;
    }
    final id = 'custom-${candidates.length + 1}';
    final totalMinutes = end.difference(start).inMinutes;
    final transitMinutes = totalMinutes >= 90 ? 20 : 0;
    final activityStart = start.add(Duration(minutes: transitMinutes));
    final activityEnd = end.subtract(Duration(minutes: transitMinutes));
    final activityMinutes = activityEnd.difference(activityStart).inMinutes;
    final nodes = <Map<String, dynamic>>[];

    if (transitMinutes > 0) {
      nodes.add({
        'node_id': '$id-n1',
        'start': RoomTime.toIso8601(start),
        'end': RoomTime.toIso8601(activityStart),
        'kind': 'transit',
        'transport': TransportCodes.normalize(transport),
      });
    }

    final slotMinutes = activityMinutes ~/ placeTags.length;
    for (var i = 0; i < placeTags.length; i++) {
      final slotStart = activityStart.add(Duration(minutes: slotMinutes * i));
      final slotEnd = i == placeTags.length - 1
          ? activityEnd
          : activityStart.add(Duration(minutes: slotMinutes * (i + 1)));
      nodes.add({
        'node_id': '$id-a${i + 1}',
        'start': RoomTime.toIso8601(slotStart),
        'end': RoomTime.toIso8601(slotEnd),
        'kind': 'activity',
        'place_tag': placeTags[i],
        'indoor': indoor,
      });
    }

    if (transitMinutes > 0) {
      nodes.add({
        'node_id': '$id-n_ret',
        'start': RoomTime.toIso8601(activityEnd),
        'end': RoomTime.toIso8601(end),
        'kind': 'transit',
        'transport': TransportCodes.normalize(transport),
      });
    }

    final cents = costYuan * 100;
    candidates.add({
      'candidate_id': id,
      'display_name': trimmedName,
      'window': {
        'start': RoomTime.toIso8601(start),
        'end': RoomTime.toIso8601(end),
      },
      'cost_per_member': {
        for (final person in members) person['member_id'] as String: cents,
      },
      'nodes': nodes,
      'source': {
        'type': 'custom',
        'note': '团队自定义提案',
        'retrieved_at': RoomTime.toIso8601(DateTime.now().toUtc()),
      },
      'deprecated': false,
      'custom': true,
    });
    notifyListeners();
    return true;
  }

  int voteCount(String candidateId) =>
      votes.values.where((vote) => vote == candidateId).length;

  bool hasVotedFor(String candidateId) => votes[activeMemberId] == candidateId;

  List<String> interestMatches(Map<String, dynamic> item) {
    final placeTags = _maps(item['nodes'])
        .where((node) => node['kind'] == 'activity')
        .map((node) => node['place_tag'] as String?)
        .whereType<String>()
        .toSet();
    return members
        .where((person) {
          final pref = preference(person['member_id'] as String);
          return pref.interests.any(
            (interest) =>
                (PlanScoring.tagsByInterest[interest] ?? const <String>{}).any(
                  placeTags.contains,
                ),
          );
        })
        .map((person) => person['display_name'] as String)
        .toList();
  }

  void toggleVote(String candidateId, {bool allowCompromise = false}) {
    if (!allSubmitted || phase != TripPhase.collecting) return;
    final status = checkCandidate(candidate(candidateId)).status;
    if (status != CandidateStatus.feasible && !allowCompromise) {
      return;
    }
    if (votes[activeMemberId] == candidateId) {
      votes.remove(activeMemberId);
    } else {
      votes[activeMemberId] = candidateId;
    }
    notifyListeners();
  }

  CandidateCheck checkCandidate(Map<String, dynamic> item) {
    for (final person in members) {
      final id = person['member_id'] as String;
      final pref = preference(id);
      if (!_isPreferenceValid(pref)) {
        return CandidateCheck(
          CandidateStatus.incomplete,
          '请先补全${person['display_name']}的可用时间和交通方式。',
          memberId: id,
          ruleId: 'R-DATA-01',
        );
      }
    }

    final window = Map<String, dynamic>.from(item['window'] as Map);
    final start = RoomTime.parse(window['start'] as String);
    final end = RoomTime.parse(window['end'] as String);
    for (final person in members) {
      final id = person['member_id'] as String;
      final pref = preference(id);
      if (pref.startAt.isAfter(start) || pref.endAt.isBefore(end)) {
        return CandidateCheck(
          CandidateStatus.infeasible,
          '${person['display_name']}的可用时间无法覆盖整段行程。',
          memberId: id,
          ruleId: 'R-TIME-01',
        );
      }
    }

    final costs = Map<String, dynamic>.from(item['cost_per_member'] as Map);
    for (final person in members) {
      final id = person['member_id'] as String;
      final cost = costs[id] as int;
      final cap = preference(id).budgetCap;
      if (cost > cap) {
        final over = (cost - cap) ~/ 100;
        return CandidateCheck(
          CandidateStatus.infeasible,
          '${person['display_name']}承担 ¥${cost ~/ 100}，超过预算上限 ¥${cap ~/ 100}${over > 0 ? ' ¥$over' : ''}。',
          memberId: id,
          ruleId: 'R-BUD-01',
        );
      }
    }

    final nodes = _maps(item['nodes']);
    for (final person in members) {
      final id = person['member_id'] as String;
      final pref = preference(id);
      for (final node in nodes) {
        if (node['kind'] == 'transit' &&
            !pref.transport.contains(
              TransportCodes.normalize(node['transport'] as String),
            )) {
          return CandidateCheck(
            CandidateStatus.infeasible,
            '${person['display_name']}不接受${_transportName(node['transport'] as String, pref)}。',
            memberId: id,
            ruleId: 'R-TRANS-01',
          );
        }
        if (node['kind'] == 'activity' &&
            pref.taboos.contains(node['place_tag'])) {
          return CandidateCheck(
            CandidateStatus.infeasible,
            '${person['display_name']}的地点禁忌与「${node['place_tag']}」冲突。',
            memberId: id,
            ruleId: 'R-TABOO-01',
          );
        }
      }
    }

    return const CandidateCheck(CandidateStatus.feasible, '四人约束均满足。');
  }

  bool selectCandidate(String id, {bool allowCompromise = false}) {
    if (!isOrganizer || !allSubmitted || phase == TripPhase.executing) {
      return false;
    }
    final status = checkCandidate(candidate(id)).status;
    if (status != CandidateStatus.feasible && !allowCompromise) {
      return false;
    }
    if (selectedCandidateId == id) return true;
    selectedCandidateId = id;
    planVersion++;
    confirmedMembers.clear();
    phase = TripPhase.confirming;
    notifyListeners();
    return true;
  }

  bool selectMajorityWinner() {
    final tally = voteTally;
    if (tally.winnerId == null || tally.isTie) return false;
    return selectCandidate(
      tally.winnerId!,
      allowCompromise: allCandidatesConflicting,
    );
  }

  bool confirmSelection() {
    if (phase != TripPhase.confirming || selectedCandidateId == null) {
      return false;
    }
    if (confirmedMembers.add(activeMemberId)) {
      confirmationHistory.add(
        PlanConfirmation(
          memberId: activeMemberId,
          version: currentVersion,
          confirmedAt: DateTime.now().toUtc(),
        ),
      );
    }
    notifyListeners();
    return true;
  }

  int confirmAllPending() {
    if (phase != TripPhase.confirming || selectedCandidateId == null) return 0;
    var count = 0;
    final now = DateTime.now().toUtc();
    for (final person in members) {
      final id = person['member_id'] as String;
      if (confirmedMembers.add(id)) {
        confirmationHistory.add(
          PlanConfirmation(
            memberId: id,
            version: currentVersion,
            confirmedAt: now,
          ),
        );
        count++;
      }
    }
    if (count > 0) notifyListeners();
    return count;
  }

  bool startTrip() {
    if (!isOrganizer ||
        phase != TripPhase.confirming ||
        !allConfirmed ||
        selectedCandidateId == null) {
      return false;
    }
    activeNodes = _maps(candidate(selectedCandidateId!)['nodes']);
    activeCosts = Map<String, int>.from(
      candidate(selectedCandidateId!)['cost_per_member'] as Map,
    );
    checkedInNodeIds.clear();
    pendingEmergency = null;
    phase = TripPhase.executing;
    notifyListeners();
    return true;
  }

  void toggleNodeCheckIn(String nodeId) {
    if (phase != TripPhase.executing) return;
    if (!checkedInNodeIds.add(nodeId)) {
      checkedInNodeIds.remove(nodeId);
    }
    notifyListeners();
  }

  void toggleChecklistItem(String label) {
    if (!checklist.containsKey(label)) return;
    checklist[label] = !(checklist[label] ?? false);
    notifyListeners();
  }

  void addChecklistItem(String label) {
    final trimmed = label.trim();
    if (trimmed.isEmpty) return;
    checklist.putIfAbsent(trimmed, () => false);
    notifyListeners();
  }

  void resetSession() {
    _initializeFromFixture();
    notifyListeners();
  }

  List<EmergencyOption> emergencyOptionsFor(EmergencyScenario scenario) {
    return ContingencyEngine.buildOptions(
      scenario: scenario,
      activeNodes: activeNodes,
      activeCosts: activeCosts,
      memberIds: members.map((m) => m['member_id'] as String).toList(),
    );
  }

  EmergencyPreview? previewEmergency(
    EmergencyScenario scenario, {
    String? optionId,
  }) {
    if (!isOrganizer || phase != TripPhase.executing || activeNodes.isEmpty) {
      return null;
    }
    final options = emergencyOptionsFor(scenario);
    if (options.isEmpty) return null;
    final chosen = optionId == null
        ? options.first
        : options.firstWhere(
            (o) => o.optionId == optionId,
            orElse: () => options.first,
          );
    pendingEmergency = EmergencyPreview(
      previewId:
          'emg-${DateTime.now().microsecondsSinceEpoch}-${++_previewSequence}',
      baseVersion: currentVersion,
      createdAt: DateTime.now().toUtc(),
      option: chosen,
    );
    notifyListeners();
    return pendingEmergency;
  }

  void cancelEmergency() {
    if (!isOrganizer) return;
    pendingEmergency = null;
    notifyListeners();
  }

  bool applyEmergency() {
    final preview = pendingEmergency;
    if (!isOrganizer || preview == null || phase != TripPhase.executing) {
      return false;
    }
    if (preview.baseVersion != currentVersion) {
      pendingEmergency = null;
      notifyListeners();
      return false;
    }
    activeNodes = preview.option.updatedNodes
        .map((n) => Map<String, dynamic>.from(n))
        .toList();
    activeCosts = Map<String, int>.from(preview.option.updatedCosts);
    pendingEmergency = null;
    planVersion += 1;
    confirmedMembers.clear();
    emergencyAuditLog.add(
      '${preview.option.scenario.title} → ${preview.option.title}（${preview.baseVersion}→$currentVersion）',
    );
    changeApplications.add(
      ChangeApplication(
        actorMemberId: activeMemberId,
        baseVersion: preview.baseVersion,
        version: currentVersion,
        previewId: preview.previewId,
        confirmedAt: DateTime.now().toUtc(),
      ),
    );
    notifyListeners();
    return true;
  }

  RainPreview? previewRain({String? replacementId}) {
    rainFeedback = null;
    if (!isOrganizer ||
        phase != TripPhase.executing ||
        (pendingRain != null && replacementId == null) ||
        rainApplied ||
        selectedCandidateId != 'c02') {
      return null;
    }
    final targetId = rainTargetNodeId;
    if (targetId == null) return null;
    final node = activeNodes.firstWhere(
      (item) => item['node_id'] == targetId,
      orElse: () => <String, dynamic>{},
    );
    if (node.isEmpty || node['indoor'] == true) return null;

    final spec = rainReplacementOptions.firstWhere(
      (item) =>
          (item['replacement_id'] as String? ?? '') ==
          (replacementId ??
              (pendingRain?.replacementId ??
                  rainReplacementOptions.first['replacement_id'] as String?)),
      orElse: () => rainReplacementOptions.first,
    );
    final chosenId = spec['replacement_id'] as String? ?? 'rain-default';
    final sourceNode = Map<String, dynamic>.from(spec['node'] as Map);
    final replacementWindow = Map<String, dynamic>.from(
      rainEvent['window'] as Map,
    );
    final replacementStart = RoomTime.parse(
      replacementWindow['start'] as String,
    );
    final replacementEnd = RoomTime.parse(replacementWindow['end'] as String);
    final targetStart = RoomTime.parse(node['start'] as String);
    final targetEnd = RoomTime.parse(node['end'] as String);
    if (!replacementEnd.isAfter(replacementStart) ||
        !replacementStart.isBefore(targetEnd) ||
        !replacementEnd.isAfter(targetStart) ||
        spec['replaces'] != targetId) {
      return null;
    }
    final replacement = <String, dynamic>{
      ...sourceNode,
      'display_name':
          spec['display_name'] as String? ??
          _placeName(
            spec['node'] is Map
                ? (spec['node'] as Map)['place_tag'] as String? ?? ''
                : '',
          ),
    };
    final nextNodes = activeNodes
        .map((item) => item['node_id'] == targetId ? replacement : item)
        .toList();
    final check = checkCandidate({
      ...candidate(selectedCandidateId!),
      'nodes': nextNodes,
      'cost_per_member': spec['cost_per_member'],
    });
    if (check.status != CandidateStatus.feasible) {
      rainFeedback = check.message;
      return null;
    }
    pendingRain = RainPreview(
      previewId:
          'rain-preview-${DateTime.now().microsecondsSinceEpoch}-${++_previewSequence}',
      baseVersion: currentVersion,
      createdAt: DateTime.now().toUtc(),
      affectedNodeId: targetId,
      replacementId: chosenId,
      replacement: replacement,
      costPerMember: Map<String, int>.unmodifiable(
        Map<String, int>.from(spec['cost_per_member'] as Map),
      ),
      reason:
          '该户外活动与 $rainWindowLabel 的模拟降雨重叠，已选择「${replacement['display_name']}」，其他节点保留。',
    );
    selectedRainReplacementId = chosenId;
    notifyListeners();
    return pendingRain;
  }

  void cancelRain() {
    if (!isOrganizer) return;
    pendingRain = null;
    selectedRainReplacementId = null;
    notifyListeners();
  }

  bool applyRain() {
    final preview = pendingRain;
    if (!isOrganizer || preview == null || phase != TripPhase.executing) {
      return false;
    }
    if (preview.baseVersion != currentVersion ||
        activeNodes.every(
          (node) => node['node_id'] != preview.affectedNodeId,
        )) {
      rainFeedback = '此预览已过期，请按当前行程重新生成。';
      pendingRain = null;
      selectedRainReplacementId = null;
      notifyListeners();
      return false;
    }
    activeNodes = activeNodes.map((node) {
      if (node['node_id'] == preview.affectedNodeId) return preview.replacement;
      return node;
    }).toList();
    activeCosts = Map<String, int>.from(preview.costPerMember);
    pendingRain = null;
    selectedRainReplacementId = null;
    rainApplied = true;
    planVersion += 1;
    confirmedMembers.clear();
    changeApplications.add(
      ChangeApplication(
        actorMemberId: activeMemberId,
        baseVersion: preview.baseVersion,
        version: currentVersion,
        previewId: preview.previewId,
        confirmedAt: DateTime.now().toUtc(),
      ),
    );
    notifyListeners();
    return true;
  }

  String buildShareSummary() {
    final buffer = StringBuffer();
    buffer.writeln('【同行计划 · 行程确认单】');
    buffer.writeln('集合地点：$originName');
    buffer.writeln(
      '确认方案：${selectedCandidateName ?? '未选定'}（$currentVersion）',
    );
    buffer.writeln('共同时间：$commonWindowLabel');
    if (activeNodes.isNotEmpty) {
      buffer.writeln('行程节点：');
      for (final node in activeNodes) {
        final time =
            '${_roomClock(node['start'] as String)}–${_roomClock(node['end'] as String)}';
        final label = node['kind'] == 'transit'
            ? '${_transportName(node['transport'] as String)}出行'
            : (node['display_name'] as String? ??
                _placeName(node['place_tag'] as String? ?? ''));
        buffer.writeln('- $time $label');
      }
    }
    if (activeCosts.isNotEmpty) {
      final totalCents = activeCosts.values.fold<int>(0, (a, b) => a + b);
      buffer.writeln(
        '费用合计：¥${(totalCents / 100).toStringAsFixed(0)}（${members.map((m) => '${m['display_name']} ¥${((activeCosts[m['member_id']] ?? 0) / 100).toStringAsFixed(0)}').join('、')}）',
      );
    }
    return buffer.toString().trimRight();
  }
}

List<Map<String, dynamic>> _maps(dynamic source) => (source as List)
    .map((item) => Map<String, dynamic>.from(item as Map))
    .toList();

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

String _roomClock(String value) {
  final wall = RoomTime.toWallTime(RoomTime.parse(value));
  return '${wall.hour.toString().padLeft(2, '0')}:${wall.minute.toString().padLeft(2, '0')}';
}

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
            : '其他交通',
      _ => value,
    };
