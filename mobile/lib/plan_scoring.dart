import 'room_time.dart';
import 'transport_codes.dart';

class MemberPreferenceView {
  const MemberPreferenceView({
    required this.memberId,
    required this.displayName,
    required this.budgetCap,
    required this.startAt,
    required this.endAt,
    required this.transport,
    required this.interests,
    required this.taboos,
    this.walkTolerance = 3000,
    this.customTransport = '',
  });

  final String memberId;
  final String displayName;
  final int budgetCap;
  final DateTime startAt;
  final DateTime endAt;
  final Set<String> transport;
  final Set<String> interests;
  final Set<String> taboos;
  final int walkTolerance;
  final String customTransport;
}

class RuleConflict {
  const RuleConflict({
    required this.ruleId,
    required this.memberId,
    required this.memberName,
    required this.message,
    required this.severity,
  });

  final String ruleId;
  final String memberId;
  final String memberName;
  final String message;

  /// 1 = minor budget/window delta, 2 = transport mismatch, 3 = hard taboo/large time gap
  final int severity;
}

class CandidateScore {
  const CandidateScore({
    required this.totalScore,
    required this.conflictScore,
    required this.similarityScore,
    required this.resilienceScore,
    required this.conflicts,
    required this.matchedMembers,
    required this.summary,
    this.viewerInterestHit,
  });

  final int totalScore;
  final int conflictScore;
  final int similarityScore;
  final int resilienceScore;
  final List<RuleConflict> conflicts;
  final List<String> matchedMembers;
  final String summary;

  /// Null for neutral scores and previews without a per-member service result.
  final bool? viewerInterestHit;
}

class VoteTally {
  const VoteTally({
    required this.winnerId,
    required this.topVotes,
    required this.isTie,
    required this.tiedIds,
    required this.totalVotes,
  });

  final String? winnerId;
  final int topVotes;
  final bool isTie;
  final List<String> tiedIds;
  final int totalVotes;
}

class NegotiationMessage {
  const NegotiationMessage({
    required this.id,
    required this.memberId,
    required this.authorName,
    required this.role,
    required this.topic,
    required this.content,
    required this.createdAt,
  });

  final String id;
  final String memberId;
  final String authorName;
  final String role;
  final String topic;
  final String content;
  final DateTime createdAt;

  factory NegotiationMessage.fromJson(Map<String, dynamic> json) =>
      NegotiationMessage(
        id: json['id']?.toString() ?? '',
        memberId: json['member_id']?.toString() ?? '',
        authorName: json['author_name']?.toString() ?? '',
        role: json['role']?.toString() ?? 'member',
        topic: json['topic']?.toString() ?? '方案协商',
        content: json['content']?.toString() ?? '',
        createdAt: DateTime.tryParse(json['created_at']?.toString() ?? '') ??
            DateTime.now().toUtc(),
      );

  Map<String, dynamic> toJson() => {
    'id': id,
    'member_id': memberId,
    'author_name': authorName,
    'role': role,
    'topic': topic,
    'content': content,
    'created_at': createdAt.toIso8601String(),
  };
}

enum EmergencyScenario {
  rain('突发降雨', '室外活动遇雨，切换至同预算室内场馆'),
  venueClosure('场馆临时闭馆', '原定活动点临时闭馆或满额，平滑替换周边备选'),
  transitDisruption('交通延误换乘', '地铁停运或高峰拥堵，切换替代出行方式'),
  memberDelay('成员临时晚到', '有人临时晚到 30 分钟，调整集合节奏并守住返程时间');

  const EmergencyScenario(this.title, this.subtitle);

  final String title;
  final String subtitle;
}

class EmergencyOption {
  const EmergencyOption({
    required this.optionId,
    required this.scenario,
    required this.title,
    required this.description,
    required this.affectedNodeId,
    required this.updatedNodes,
    required this.updatedCosts,
    required this.costDeltaPerPersonYuan,
  });

  final String optionId;
  final EmergencyScenario scenario;
  final String title;
  final String description;
  final String affectedNodeId;
  final List<Map<String, dynamic>> updatedNodes;
  final Map<String, int> updatedCosts;
  final int costDeltaPerPersonYuan;
}

class EmergencyPreview {
  const EmergencyPreview({
    required this.previewId,
    required this.baseVersion,
    required this.createdAt,
    required this.option,
  });

  final String previewId;
  final String baseVersion;
  final DateTime createdAt;
  final EmergencyOption option;
}

class PlanScoring {
  PlanScoring._();

  static const tagsByInterest = <String, Set<String>>{
    'movie': {'movie', 'cinema'},
    'shopping': {'shopping', 'mall'},
    'photo': {'photo_studio', 'plaza'},
    'outdoor': {'plaza', 'yellow_river'},
    'exhibition': {'gallery', 'gallery_indoor', 'art_center'},
    'museum': {'museum'},
    'craft': {'workshop'},
  };

  static CandidateScore scoreOfflineCandidate({
    required Map<String, dynamic> candidate,
    required List<MemberPreferenceView> members,
  }) {
    final conflicts = <RuleConflict>[];
    final nodes = (candidate['nodes'] as List? ?? const [])
        .whereType<Map>()
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
    final window = candidate['window'] as Map?;
    final costs = (candidate['cost_per_member'] as Map?) ?? const {};

    DateTime? start;
    DateTime? end;
    if (window != null && window['start'] != null && window['end'] != null) {
      start = RoomTime.parse(window['start'] as String);
      end = RoomTime.parse(window['end'] as String);
    }

    var penalty = 0;
    var comfortSum = 0.0;
    var comfortCount = 0;

    for (final m in members) {
      if (!m.endAt.isAfter(m.startAt) || m.transport.isEmpty) {
        conflicts.add(
          RuleConflict(
            ruleId: 'R-DATA-01',
            memberId: m.memberId,
            memberName: m.displayName,
            message: '资料未补全',
            severity: 2,
          ),
        );
        penalty += 12;
      }

      if (start != null && end != null) {
        if (m.startAt.isAfter(start) || m.endAt.isBefore(end)) {
          final startGapMin = m.startAt.isAfter(start)
              ? m.startAt.difference(start).inMinutes
              : 0;
          final endGapMin = m.endAt.isBefore(end)
              ? end.difference(m.endAt).inMinutes
              : 0;
          final maxGap = startGapMin > endGapMin ? startGapMin : endGapMin;
          final sev = maxGap > 45 ? 3 : 1;
          conflicts.add(
            RuleConflict(
              ruleId: 'R-TIME-01',
              memberId: m.memberId,
              memberName: m.displayName,
              message: '时间缺口约 $maxGap 分钟',
              severity: sev,
            ),
          );
          penalty += sev == 3 ? 16 : 9;
        }
      }

      final cost = costs[m.memberId] as int?;
      if (cost != null) {
        if (cost > m.budgetCap) {
          final overYuan = ((cost - m.budgetCap) / 100).ceil();
          final sev = overYuan > 20 ? 3 : 1;
          conflicts.add(
            RuleConflict(
              ruleId: 'R-BUD-01',
              memberId: m.memberId,
              memberName: m.displayName,
              message: '预算超出 ¥$overYuan',
              severity: sev,
            ),
          );
          penalty += sev == 3 ? 16 : 7;
        } else if (m.budgetCap > 0) {
          comfortSum += ((m.budgetCap - cost) / m.budgetCap).clamp(0.0, 1.0);
          comfortCount++;
        }
      }

      for (final node in nodes) {
        if (node['kind'] == 'transit') {
          final t = TransportCodes.normalize(node['transport']?.toString() ?? '');
          if (t.isNotEmpty && !m.transport.contains(t)) {
            conflicts.add(
              RuleConflict(
                ruleId: 'R-TRANS-01',
                memberId: m.memberId,
                memberName: m.displayName,
                message: '不接受该交通方式',
                severity: 2,
              ),
            );
            penalty += 12;
            break;
          }
        }
        if (node['kind'] == 'activity') {
          final tag = node['place_tag']?.toString() ?? '';
          if (m.taboos.contains(tag)) {
            conflicts.add(
              RuleConflict(
                ruleId: 'R-TABOO-01',
                memberId: m.memberId,
                memberName: m.displayName,
                message: '命中禁忌地点「$tag」',
                severity: 3,
              ),
            );
            penalty += 18;
            break;
          }
        }
      }
    }

    final conflictScore = (50 - penalty).clamp(0, 50);

    // Similarity score (0-35): interest coverage across members + budget headroom
    final placeTags = nodes
        .where((n) => n['kind'] == 'activity')
        .map((n) => n['place_tag']?.toString())
        .whereType<String>()
        .toSet();
    final matchedMembers = <String>[];
    for (final m in members) {
      final hit = m.interests.any(
        (interest) =>
            (tagsByInterest[interest] ?? const <String>{}).any(placeTags.contains),
      );
      if (hit) matchedMembers.add(m.displayName);
    }
    final memberRatio = members.isEmpty ? 0.0 : matchedMembers.length / members.length;
    final avgComfort = comfortCount == 0 ? 0.4 : comfortSum / comfortCount;
    final similarityScore = (memberRatio * 26 + avgComfort * 9).round().clamp(0, 35);

    // Resilience score (0-15): indoor weather safety + clean window fit
    final activities = nodes.where((n) => n['kind'] == 'activity').toList();
    final allIndoor =
        activities.isNotEmpty && activities.every((n) => n['indoor'] == true);
    var resilience = allIndoor ? 11 : 6;
    if (start != null && end != null) {
      final durMin = end.difference(start).inMinutes;
      if (durMin >= 120 && durMin <= 240) resilience += 4;
    }
    final resilienceScore = resilience.clamp(0, 15);

    final total = (conflictScore + similarityScore + resilienceScore).clamp(0, 100);
    final summary = conflicts.isEmpty
        ? '零冲突 · 命中${matchedMembers.length}人兴趣${allIndoor ? ' · 全室内' : ''}'
        : '${conflicts.length}处待协调 · 命中${matchedMembers.length}人兴趣';

    return CandidateScore(
      totalScore: total,
      conflictScore: conflictScore,
      similarityScore: similarityScore,
      resilienceScore: resilienceScore,
      conflicts: conflicts,
      matchedMembers: matchedMembers,
      summary: summary,
    );
  }

  static CandidateScore scoreOnlineCandidate({
    required Map<String, dynamic> candidate,
    String? viewerMemberId,
    required List<String> myInterests,
    required int? myBudgetCents,
    required Set<String> commonTransports,
    required int memberCount,
  }) {
    final result = candidate['rule_result'];
    final status = result is Map ? result['status']?.toString() : null;
    final reason = result is Map ? result['message']?.toString() : null;
    final conflicts = <RuleConflict>[];

    var conflictScore = switch (status) {
      'feasible' => 50,
      'incomplete' => 32,
      'infeasible' => 20,
      _ => 38,
    };
    if (status == 'infeasible') {
      conflicts.add(
        RuleConflict(
          ruleId: (result as Map)['rule_id']?.toString() ?? 'R-CONFLICT',
          memberId: result['member_id']?.toString() ?? '',
          memberName: '团队成员',
          message: reason ?? '存在硬约束冲突',
          severity: 2,
        ),
      );
    }

    final nodes = (candidate['nodes'] as List? ?? const [])
        .whereType<Map>()
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
    final placeTags = nodes
        .where((n) => n['kind'] == 'activity')
        .map((n) => n['place_tag']?.toString())
        .whereType<String>()
        .toSet();

    // A place can cover several interests, even when it has a single primary
    // place_tag. Use only this viewer's result from the published batch.
    final score = candidate['score'];
    final members = score is Map ? score['members'] : null;
    final viewer = members is Map && viewerMemberId != null
        ? members[viewerMemberId]
        : null;
    final tags = viewer is Map ? viewer['matched_tags'] : null;
    final neutral = viewer is Map && viewer['used_neutral_score'] == true;
    final matched = <String>[];
    bool? viewerInterestHit;
    if (!neutral) {
      if (tags is List && tags.every((t) => t is String && t.trim().isNotEmpty)) {
        matched.addAll(tags.cast<String>());
        viewerInterestHit = matched.isNotEmpty;
      } else {
        // A local preview or an older response may have only place tags.
        for (final interest in myInterests) {
          if (placeTags.contains(interest) ||
              (tagsByInterest[interest]?.any(placeTags.contains) ?? false)) {
            matched.add(interest);
          }
        }
      }
    }

    var simScore = 16;
    if (matched.isNotEmpty) simScore += 10;
    final transitTags = nodes
        .where((n) => n['kind'] == 'transit')
        .map((n) => TransportCodes.normalize(n['transport']?.toString() ?? ''))
        .where((t) => t.isNotEmpty)
        .toSet();
    if (transitTags.isNotEmpty &&
        commonTransports.isNotEmpty &&
        transitTags.every(commonTransports.contains)) {
      simScore += 5;
    }

    final costs = candidate['cost_per_member'];
    if (costs is Map && myBudgetCents != null && costs.isNotEmpty) {
      final own = viewerMemberId == null ? null : costs[viewerMemberId];
      final first = costs.values.first;
      final share = own is int
          ? own
          : first is int && costs.values.every((value) => value == first)
              ? first
              : null;
      if (share != null && share > 0) {
        if (share <= myBudgetCents) {
          simScore += 4;
        } else {
          conflictScore = (conflictScore - 6).clamp(0, 50);
        }
      }
    }
    simScore = simScore.clamp(0, 35);

    final activities = nodes.where((n) => n['kind'] == 'activity').toList();
    final allIndoor =
        activities.isNotEmpty && activities.every((n) => n['indoor'] == true);
    final resilienceScore = allIndoor ? 14 : 9;
    final total = (conflictScore + simScore + resilienceScore).clamp(0, 100);

    final summary = status == 'feasible'
        ? '全员约束满足${allIndoor ? ' · 全室内稳健' : ' · 含户外节点'}'
        : (reason ?? '待协商冲突项');

    return CandidateScore(
      totalScore: total,
      conflictScore: conflictScore,
      similarityScore: simScore,
      resilienceScore: resilienceScore,
      conflicts: conflicts,
      matchedMembers: matched,
      summary: summary,
      viewerInterestHit: viewerInterestHit,
    );
  }

  static VoteTally tallyVotes(Map<String, int> counts) {
    var total = 0;
    var top = 0;
    final tied = <String>[];
    for (final entry in counts.entries) {
      if (entry.value <= 0) continue;
      total += entry.value;
      if (entry.value > top) {
        top = entry.value;
        tied
          ..clear()
          ..add(entry.key);
      } else if (entry.value == top) {
        tied.add(entry.key);
      }
    }
    return VoteTally(
      winnerId: tied.length == 1 ? tied.first : null,
      topVotes: top,
      isTie: tied.length > 1,
      tiedIds: tied,
      totalVotes: total,
    );
  }
}

class ContingencyEngine {
  ContingencyEngine._();

  static List<EmergencyOption> buildOptions({
    required EmergencyScenario scenario,
    required List<Map<String, dynamic>> activeNodes,
    required Map<String, int> activeCosts,
    required List<String> memberIds,
  }) {
    if (activeNodes.isEmpty) return const [];
    final baseCosts = <String, int>{
      for (final id in memberIds) id: activeCosts[id] ?? 6400,
    };

    switch (scenario) {
      case EmergencyScenario.rain:
        final target = activeNodes.firstWhere(
          (n) => n['kind'] == 'activity' && n['indoor'] == false,
          orElse: () => activeNodes.firstWhere(
            (n) => n['kind'] == 'activity',
            orElse: () => activeNodes.first,
          ),
        );
        final targetId = target['node_id']?.toString() ?? 'node-1';
        const presets = [
          ('rain-gallery', '室内摄影展厅', 'gallery_indoor', 0),
          ('rain-museum', '室内博物馆', 'museum', 0),
          ('rain-craft', '室内手作工坊', 'workshop', 4),
          ('rain-cinema', '附近影院观影', 'cinema', 8),
        ];
        return presets.map((p) {
          final updatedNodes = activeNodes.map((node) {
            if (node['node_id'] != targetId) return Map<String, dynamic>.from(node);
            return <String, dynamic>{
              ...node,
              'node_id': '$targetId-${p.$1}',
              'place_tag': p.$3,
              'display_name': p.$2,
              'indoor': true,
            };
          }).toList();
          final updatedCosts = _addCostDelta(baseCosts, p.$4 * 100);
          return EmergencyOption(
            optionId: p.$1,
            scenario: scenario,
            title: p.$2,
            description: '仅替换受降雨影响的节点为室内「${p.$2}」，其余行程不变。',
            affectedNodeId: targetId,
            updatedNodes: updatedNodes,
            updatedCosts: updatedCosts,
            costDeltaPerPersonYuan: p.$4,
          );
        }).toList();

      case EmergencyScenario.venueClosure:
        final target = activeNodes.firstWhere(
          (n) => n['kind'] == 'activity',
          orElse: () => activeNodes.first,
        );
        final targetId = target['node_id']?.toString() ?? 'node-1';
        const presets = [
          ('close-art', '城市艺术中心特展', 'gallery_indoor', 5),
          ('close-museum', '甘肃省博物馆分馆', 'museum', 0),
          ('close-workshop', '文创手作体验馆', 'workshop', 6),
        ];
        return presets.map((p) {
          final updatedNodes = activeNodes.map((node) {
            if (node['node_id'] != targetId) return Map<String, dynamic>.from(node);
            return <String, dynamic>{
              ...node,
              'node_id': '$targetId-${p.$1}',
              'place_tag': p.$3,
              'display_name': p.$2,
              'indoor': true,
            };
          }).toList();
          final updatedCosts = _addCostDelta(baseCosts, p.$4 * 100);
          return EmergencyOption(
            optionId: p.$1,
            scenario: scenario,
            title: p.$2,
            description: '同城顺路替代场馆「${p.$2}」，步行接驳时间在 10 分钟内。',
            affectedNodeId: targetId,
            updatedNodes: updatedNodes,
            updatedCosts: updatedCosts,
            costDeltaPerPersonYuan: p.$4,
          );
        }).toList();

      case EmergencyScenario.transitDisruption:
        final target = activeNodes.firstWhere(
          (n) => n['kind'] == 'transit',
          orElse: () => activeNodes.first,
        );
        final targetId = target['node_id']?.toString() ?? 'transit-1';
        const presets = [
          ('transit-bus', '改乘直达公交', 'bus', 0, '费用不变，单程约增加 10 分钟缓冲'),
          ('transit-taxi', '四人拼车打车直达', 'taxi', 8, '点对点直达节省体力，人均约增加 ¥8'),
          ('transit-bike', '沿滨河骑行前往', 'bicycle', -2, '绿色灵活无堵车风险，人均节省 ¥2'),
        ];
        return presets.map((p) {
          final updatedNodes = activeNodes.map((node) {
            if (node['kind'] != targetId) return Map<String, dynamic>.from(node);
            return <String, dynamic>{
              ...node,
              'node_id': '$targetId-${p.$1}',
              'transport': p.$3,
            };
          }).toList();
          final updatedCosts = _addCostDelta(baseCosts, p.$4 * 100);
          return EmergencyOption(
            optionId: p.$1,
            scenario: scenario,
            title: p.$2,
            description: p.$5,
            affectedNodeId: targetId,
            updatedNodes: updatedNodes,
            updatedCosts: updatedCosts,
            costDeltaPerPersonYuan: p.$4,
          );
        }).toList();

      case EmergencyScenario.memberDelay:
        final firstNode = activeNodes.first;
        final firstId = firstNode['node_id']?.toString() ?? 'node-1';
        final shiftedAll = activeNodes.map((node) {
          final s = RoomTime.parse(node['start'] as String).add(const Duration(minutes: 30));
          final e = RoomTime.parse(node['end'] as String).add(const Duration(minutes: 30));
          return <String, dynamic>{
            ...node,
            'start': RoomTime.toIso8601(s),
            'end': RoomTime.toIso8601(e),
          };
        }).toList();

        final trimmedNodes = <Map<String, dynamic>>[];
        for (var i = 0; i < activeNodes.length; i++) {
          final node = Map<String, dynamic>.from(activeNodes[i]);
          if (i == 0) {
            final s = RoomTime.parse(node['start'] as String).add(const Duration(minutes: 30));
            final e = RoomTime.parse(node['end'] as String).add(const Duration(minutes: 30));
            node['start'] = RoomTime.toIso8601(s);
            node['end'] = RoomTime.toIso8601(e);
          } else if (i == 1 && activeNodes.length > 2) {
            final s = RoomTime.parse(node['start'] as String).add(const Duration(minutes: 30));
            node['start'] = RoomTime.toIso8601(s);
          }
          trimmedNodes.add(node);
        }

        return [
          EmergencyOption(
            optionId: 'delay-trim',
            scenario: scenario,
            title: '延后30分钟出发 · 准点返程',
            description: '压缩首段停留 30 分钟，严格守住全员最晚返程门禁，费用不变。',
            affectedNodeId: firstId,
            updatedNodes: trimmedNodes,
            updatedCosts: baseCosts,
            costDeltaPerPersonYuan: 0,
          ),
          EmergencyOption(
            optionId: 'delay-shift',
            scenario: scenario,
            title: '整体顺延30分钟',
            description: '保留每站完整游玩时长，全天行程整体后移 30 分钟（需全员返程可宽限）。',
            affectedNodeId: firstId,
            updatedNodes: shiftedAll,
            updatedCosts: baseCosts,
            costDeltaPerPersonYuan: 0,
          ),
        ];
    }
  }

  static Map<String, int> _addCostDelta(Map<String, int> base, int deltaCents) {
    return {
      for (final entry in base.entries)
        entry.key: (entry.value + deltaCents).clamp(0, 1 << 30),
    };
  }
}

/// Local previews only. A missing room summary cannot establish a conflict.
class OnlineCandidateAutoEngine {
  OnlineCandidateAutoEngine._();

  static List<Map<String, dynamic>> generateCandidates({
    required String tripDate,
    required List<String> memberIds,
    required DateTime? commonStart,
    required DateTime? commonEnd,
    required List<String>? commonTransports,
    required int? minBudgetCents,
    required List<String> myInterests,
    required List<String> myTaboos,
    DateTime? myStartAt,
    DateTime? myEndAt,
    List<String> myTransports = const [],
    int? myBudgetCents,
    int revision = 1,
  }) {
    final ids = memberIds.isEmpty ? const ['m01'] : memberIds;
    final parsedDate = DateTime.tryParse(tripDate) ?? RoomTime.toWallTime(DateTime.now());
    final fallbackStart = RoomTime.fromWallTime(
      DateTime.utc(parsedDate.year, parsedDate.month, parsedDate.day, 13, 30),
    );
    final fallbackEnd = RoomTime.fromWallTime(
      DateTime.utc(parsedDate.year, parsedDate.month, parsedDate.day, 17, 0),
    );

    final hasCommon =
        commonStart != null &&
        commonEnd != null &&
        commonEnd.isAfter(commonStart);
    final hasMyWindow =
        myStartAt != null && myEndAt != null && myEndAt.isAfter(myStartAt);
    final baseStart = hasCommon
        ? commonStart
        : (hasMyWindow ? myStartAt : fallbackStart);
    final rawEnd = hasCommon
        ? commonEnd
        : (hasMyWindow ? myEndAt : fallbackEnd);
    final totalMin = rawEnd.difference(baseStart).inMinutes;
    final baseEnd = totalMin >= 90
        ? rawEnd
        : baseStart.add(const Duration(minutes: 180));

    final effectiveTransports = commonTransports != null && commonTransports.isNotEmpty
        ? commonTransports
        : (myTransports.isNotEmpty ? myTransports : const ['metro', 'walk']);
    final primaryTransit = effectiveTransports.contains('metro')
        ? 'metro'
        : effectiveTransports.first;
    final budgetLimit = minBudgetCents ?? myBudgetCents ?? 8000;

    final templates = [
      (
        id: 'auto-c01',
        name: '城市展馆与摄影漫步',
        cost: 6400,
        transit: primaryTransit,
        durMinutes: 195,
        acts: [
          (tag: 'gallery_indoor', title: '室内摄影展厅', indoor: true, ratio: 0.45),
          (tag: 'gallery', title: '当代艺术展览', indoor: true, ratio: 0.55),
        ],
      ),
      (
        id: 'auto-c02',
        name: '滨河广场与室内艺展',
        cost: 5800,
        transit: primaryTransit,
        durMinutes: 210,
        acts: [
          (tag: 'plaza', title: '户外广场拍照', indoor: false, ratio: 0.4),
          (tag: 'gallery', title: '室内展览', indoor: true, ratio: 0.6),
        ],
      ),
      (
        id: 'auto-c03',
        name: '省博人文与手作工坊',
        cost: 7600,
        transit: effectiveTransports.contains('bus') ? 'bus' : primaryTransit,
        durMinutes: 180,
        acts: [
          (tag: 'museum', title: '室内博物馆', indoor: true, ratio: 0.5),
          (tag: 'workshop', title: '室内手作工坊', indoor: true, ratio: 0.5),
        ],
      ),
      (
        id: 'auto-c04',
        name: '轻量影院与商圈休闲',
        cost: 8400,
        transit: effectiveTransports.contains('taxi') ? 'taxi' : primaryTransit,
        durMinutes: 165,
        acts: [
          (tag: 'cinema', title: '影院观影', indoor: true, ratio: 0.65),
          (tag: 'mall', title: '商圈茶歇漫步', indoor: true, ratio: 0.35),
        ],
      ),
    ];

    final tabooSet = myTaboos.toSet();
    final interestSet = myInterests.toSet();

    return templates.map((tpl) {
      final availMin = baseEnd.difference(baseStart).inMinutes;
      final spanMin = availMin >= tpl.durMinutes ? tpl.durMinutes : availMin;
      final winStart = baseStart;
      final winEnd = baseStart.add(Duration(minutes: spanMin));
      final transitMin = spanMin >= 120 ? 25 : 15;
      final actSpan = (spanMin - transitMin * 2).clamp(30, 600);

      final nodes = <Map<String, dynamic>>[];
      final outEnd = winStart.add(Duration(minutes: transitMin));
      nodes.add({
        'node_id': '${tpl.id}-n1',
        'start': RoomTime.toIso8601(winStart),
        'end': RoomTime.toIso8601(outEnd),
        'kind': 'transit',
        'transport': tpl.transit,
      });

      var cursor = outEnd;
      for (var i = 0; i < tpl.acts.length; i++) {
        final act = tpl.acts[i];
        final isLast = i == tpl.acts.length - 1;
        final mins = isLast
            ? winEnd.difference(cursor).inMinutes - transitMin
            : (actSpan * act.ratio).round();
        final actEnd = cursor.add(Duration(minutes: mins.clamp(20, 480)));
        nodes.add({
          'node_id': '${tpl.id}-a${i + 1}',
          'start': RoomTime.toIso8601(cursor),
          'end': RoomTime.toIso8601(actEnd),
          'kind': 'activity',
          'place_tag': act.tag,
          'display_name': act.title,
          'indoor': act.indoor,
        });
        cursor = actEnd;
      }

      nodes.add({
        'node_id': '${tpl.id}-n_ret',
        'start': RoomTime.toIso8601(cursor),
        'end': RoomTime.toIso8601(winEnd),
        'kind': 'transit',
        'transport': tpl.transit,
      });

      // Evaluate conflicts against shared room summary & current member
      String status = 'feasible';
      String? ruleId;
      String? message;

      if (commonStart != null && commonEnd != null && !commonEnd.isAfter(commonStart)) {
        status = 'infeasible';
        ruleId = 'R-TIME-01';
        message = '团队可用时间没有交集，需在协商页调整时间。';
      } else if (commonTransports != null && commonTransports.isEmpty) {
        status = 'infeasible';
        ruleId = 'R-TRANS-01';
        message = '当前没有共同接受的交通方式。';
      } else if (!effectiveTransports.contains(tpl.transit)) {
        status = 'infeasible';
        ruleId = 'R-TRANS-01';
        message = '接驳交通与团队偏好不匹配。';
      } else if (tpl.cost > budgetLimit) {
        status = 'infeasible';
        ruleId = 'R-BUD-01';
        message = '人均预算 ¥${tpl.cost ~/ 100} 高于当前最低预算上限 ¥${budgetLimit ~/ 100}。';
      } else {
        for (final act in tpl.acts) {
          if (tabooSet.contains(act.tag) ||
              (tabooSet.contains('outdoor') && !act.indoor)) {
            status = 'infeasible';
            ruleId = 'R-TABOO-01';
            message = '包含禁忌地点「${act.title}」。';
            break;
          }
        }
      }

      final hitInterests = tpl.acts
          .where(
            (a) => interestSet.any(
              (intr) =>
                  (PlanScoring.tagsByInterest[intr] ?? const <String>{})
                      .contains(a.tag),
            ),
          )
          .length;

      return <String, dynamic>{
        'candidate_id': tpl.id,
        'display_name': tpl.name,
        'window': {
          'start': RoomTime.toIso8601(winStart),
          'end': RoomTime.toIso8601(winEnd),
        },
        'cost_per_member': {for (final id in ids) id: tpl.cost},
        'nodes': nodes,
        'rule_result': {
          'status': status,
          if (ruleId != null) 'rule_id': ruleId,
          if (message != null) 'message': message,
        },
        'auto_generated': true,
        'auto_revision': revision,
        'interest_hit_count': hitInterests,
      };
    }).toList();
  }
}
