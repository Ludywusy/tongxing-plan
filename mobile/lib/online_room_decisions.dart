part of 'online_room.dart';

enum RoomDecisionAction {
  publish('POST', 'candidates/publish', returnsSnapshot: true),
  vote('PUT', 'votes/me', returnsSnapshot: true),
  select('POST', 'selection'),
  confirm('POST', 'confirmations'),
  reopen('POST', 'reopen', returnsSnapshot: true);

  const RoomDecisionAction(
    this.method,
    this.path, {
    this.returnsSnapshot = false,
  });

  final String method;
  final String path;
  final bool returnsSnapshot;
}

class RoomDecision {
  const RoomDecision._({
    required this.collectionRound,
    required this.preferenceRevision,
    required this.batch,
    required this.voting,
    required this.candidates,
    required this.selected,
    required this.locked,
    required this.confirmed,
    required this.requiredConfirmations,
  });

  final int collectionRound;
  final int preferenceRevision;
  final RoomCandidateBatch? batch;
  final RoomVoting? voting;
  final List<RoomCandidate> candidates;
  final RoomPlan? selected;
  final RoomPlan? locked;
  final Set<String> confirmed;
  final int requiredConfirmations;

  static RoomDecision? fromSnapshot(Map<String, dynamic> json) {
    final round = json['collection_round'];
    final revision = json['preference_revision'];
    if (round is! int || revision is! int) return null;

    final batch = json['candidate_batch'] as Map<String, dynamic>?;
    final voting = json['voting'] as Map<String, dynamic>?;
    final progress = json['confirmation_progress'] as Map<String, dynamic>?;
    return RoomDecision._(
      collectionRound: round,
      preferenceRevision: revision,
      batch: batch == null ? null : RoomCandidateBatch(batch),
      voting: voting == null ? null : RoomVoting(voting),
      candidates: [
        for (final item in (json['candidates'] as List? ?? []))
          RoomCandidate(item as Map<String, dynamic>),
      ],
      selected: RoomPlan.fromJson(json['selected_plan']),
      locked: RoomPlan.fromJson(json['locked_plan']),
      confirmed: (progress?['confirmed_member_ids'] as List?)
              ?.cast<String>()
              .toSet() ??
          const {},
      requiredConfirmations: progress?['required_count'] as int? ?? 0,
    );
  }
}

class RoomCandidateBatch {
  RoomCandidateBatch(Map<String, dynamic> json)
      : id = json['candidate_batch_id'] as String,
        datasetVersion = json['dataset_version'] as String,
        plannerVersion = json['planner_version'] as String,
        feasibleCount = json['feasible_count'] as int,
        summary = json['summary_message'] as String?;

  final String id;
  final String datasetVersion;
  final String plannerVersion;
  final int feasibleCount;
  final String? summary;
}

class RoomVoting {
  RoomVoting(Map<String, dynamic> json)
      : status = json['status'] as String,
        votedCount = json['voted_count'] as int,
        requiredCount = json['required_count'] as int,
        counts = (json['counts'] as Map<String, dynamic>).cast<String, int>(),
        mine = json['my_candidate_id'] as String?,
        recommended = json['recommended_candidate_id'] as String?;

  final String status;
  final int votedCount;
  final int requiredCount;
  final Map<String, int> counts;
  final String? mine;
  final String? recommended;
}

class RoomPlan {
  const RoomPlan(this.candidateId, this.version);

  final String candidateId;
  final String version;

  static RoomPlan? fromJson(dynamic json) => json is Map<String, dynamic>
      ? RoomPlan(json['candidate_id'] as String, json['version'] as String)
      : null;
}

class RoomCandidate {
  RoomCandidate(Map<String, dynamic> json)
      : id = json['candidate_id'] as String,
        title = json['display_name'] as String,
        window = json['window'] == null
            ? null
            : RoomTimeWindow.fromJson(json['window'] as Map<String, dynamic>),
        costs = (json['cost_per_member'] as Map<String, dynamic>? ?? const {})
            .cast<String, int?>(),
        teamCost = json['team_cost'] as int?,
        nodes =
            (json['nodes'] as List? ?? const []).cast<Map<String, dynamic>>(),
        source = json['source'] as Map<String, dynamic>? ?? const {},
        score = json['score'] as Map<String, dynamic>?,
        rules = json['rule_result'] as Map<String, dynamic>;

  final String id;
  final String title;
  final RoomTimeWindow? window;
  final Map<String, int?> costs;
  final int? teamCost;
  final List<Map<String, dynamic>> nodes;
  final Map<String, dynamic> source;
  final Map<String, dynamic>? score;
  final Map<String, dynamic> rules;

  String get status => rules['status'] as String;
}

typedef _DecisionCallback = Future<void> Function(
    RoomDecisionAction, Map<String, dynamic>);

class _RoomDecisionPanel extends StatelessWidget {
  const _RoomDecisionPanel({
    required this.snapshot,
    required this.decision,
    required this.disabled,
    required this.submitting,
    required this.onAction,
  });

  final RoomSnapshot snapshot;
  final RoomDecision decision;
  final bool disabled;
  final bool submitting;
  final _DecisionCallback onAction;

  bool get _organizer => snapshot.viewerMemberId == snapshot.organizerMemberId;

  @override
  Widget build(BuildContext context) {
    final batch = decision.batch;
    final voting = decision.voting;
    final selected = decision.selected;
    final locked = decision.locked;
    final ready = snapshot.members.length == snapshot.capacity &&
        snapshot.submittedCount == snapshot.requiredCount;
    final names = {
      for (final member in snapshot.members)
        member.memberId: member.displayName,
    };
    final plans = {
      for (final candidate in decision.candidates)
        candidate.id: candidate.title,
    };
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const _OnlineSectionTitle('联机候选与确认'),
          const SizedBox(height: 8),
          if (submitting) const LinearProgressIndicator(color: _onlineGreen),
          if (batch == null && _organizer)
            FilledButton(
              onPressed: disabled || !ready
                  ? null
                  : () => onAction(RoomDecisionAction.publish, {
                        'collection_round': decision.collectionRound,
                        'preference_revision': decision.preferenceRevision,
                      }),
              child: const Text('发布候选'),
            ),
          if (batch == null)
            Text(ready ? '由发起人发布可投票的候选。' : '四人提交偏好后可以发布候选。', style: _factLabel),
          if (batch != null) ...[
            _FactRow(label: '候选批次', value: batch.id),
            _FactRow(label: '数据版本', value: batch.datasetVersion),
            _FactRow(label: '规划版本', value: batch.plannerVersion),
            _FactRow(label: '可行候选', value: '${batch.feasibleCount} 条'),
            if (batch.summary case final summary?) Text(summary),
            if (voting != null)
              _FactRow(
                label: '投票',
                value: '${voting.votedCount}/${voting.requiredCount}'
                    '${voting.status == 'frozen' ? ' · 已冻结' : ''}',
              ),
            if (voting?.mine case final mine?)
              _FactRow(label: '本机投票', value: plans[mine] ?? mine),
            if (voting?.recommended case final recommendation?) ...[
              _FactRow(
                label: '推荐方案',
                value: plans[recommendation] ?? recommendation,
              ),
              const Text('票数优先。同票按群体分，再按候选编号。', style: _factLabel),
            ],
            if (selected != null) ...[
              _FactRow(
                label: '选定方案',
                value: '${plans[selected.candidateId] ?? selected.candidateId}'
                    ' · ${selected.version}',
              ),
              _FactRow(
                label: '成员确认',
                value:
                    '${decision.confirmed.length}/${decision.requiredConfirmations}',
              ),
              if (locked != null)
                _FactRow(
                  label: '已锁定',
                  value: '${plans[locked.candidateId] ?? locked.candidateId}'
                      ' · ${locked.version}',
                )
              else ...[
                _FactRow(
                  label: '待确认',
                  value: names.entries
                      .where(
                        (member) => !decision.confirmed.contains(member.key),
                      )
                      .map((member) => member.value)
                      .join('、'),
                ),
                FilledButton(
                  onPressed: disabled ||
                          decision.confirmed.contains(snapshot.viewerMemberId)
                      ? null
                      : () => onAction(RoomDecisionAction.confirm, {
                            'candidate_id': selected.candidateId,
                            'version': selected.version,
                          }),
                  child: Text(
                    decision.confirmed.contains(snapshot.viewerMemberId)
                        ? '本机已确认 ${selected.version}'
                        : '确认 ${selected.version}',
                  ),
                ),
              ],
            ],
            for (final candidate in decision.candidates)
              _candidateCard(candidate, batch, voting, selected, names),
            if (_organizer)
              OutlinedButton(
                onPressed:
                    disabled ? null : () => _confirmReopen(context, batch.id),
                child: const Text('返回收集偏好'),
              ),
          ],
        ],
      ),
    );
  }

  Widget _candidateCard(
    RoomCandidate candidate,
    RoomCandidateBatch batch,
    RoomVoting? voting,
    RoomPlan? selected,
    Map<String, String> names,
  ) {
    final voteOpen = voting?.status == 'open' && candidate.status == 'feasible';
    final myVote = voting?.mine == candidate.id;
    final canSelect = _organizer &&
        candidate.status == 'feasible' &&
        voting != null &&
        voting.votedCount == voting.requiredCount &&
        selected?.candidateId != candidate.id;
    final state = switch (candidate.status) {
      'feasible' => '可行 · ${voting?.counts[candidate.id] ?? 0} 票',
      'infeasible' => '有硬约束冲突',
      'incomplete' => '资料待补',
      _ => '状态未知',
    };
    return Padding(
      padding: const EdgeInsets.only(top: 8, bottom: 4),
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: _onlinePaper,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ExpansionTile(
              key: ValueKey('${batch.id}/${candidate.id}'),
              title: Text(candidate.title),
              subtitle: Text(
                '${candidate.id} · $state'
                '${candidate.source['is_mock'] == true ? ' · 模拟数据' : ''}',
              ),
              expandedCrossAxisAlignment: CrossAxisAlignment.start,
              childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 8),
              children: _candidateDetails(candidate, names),
            ),
            if (voteOpen || canSelect)
              Padding(
                padding: const EdgeInsets.fromLTRB(12, 0, 12, 6),
                child: Wrap(
                  spacing: 8,
                  children: [
                    if (voteOpen)
                      OutlinedButton(
                        key: ValueKey('vote-${candidate.id}'),
                        onPressed: disabled || myVote
                            ? null
                            : () => onAction(RoomDecisionAction.vote, {
                                  'candidate_batch_id': batch.id,
                                  'candidate_id': candidate.id,
                                }),
                        child: Text(
                          myVote
                              ? '已投此方案'
                              : voting?.mine == null
                                  ? '投票'
                                  : '改投',
                        ),
                      ),
                    if (canSelect)
                      FilledButton(
                        key: ValueKey('select-${candidate.id}'),
                        onPressed: disabled
                            ? null
                            : () => onAction(RoomDecisionAction.select, {
                                  'candidate_batch_id': batch.id,
                                  'candidate_id': candidate.id,
                                  'expected_plan_version': selected?.version,
                                }),
                        child: Text(selected == null ? '选定方案' : '改选方案'),
                      ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }

  List<Widget> _candidateDetails(
    RoomCandidate candidate,
    Map<String, String> names,
  ) {
    final window = candidate.window;
    final score = candidate.score;
    final memberScores = score?['members'] as Map<String, dynamic>?;
    final reasons = candidate.rules['reasons'] as List;
    final missing = candidate.rules['missing_fields'] as List;
    final source = candidate.source;
    final retrievedAt = DateTime.tryParse(
      source['retrieved_at'] as String? ?? '',
    );
    return [
      _FactRow(
        label: '行程时间',
        value: window == null
            ? '待补'
            : '${RoomTime.format(window.start)}–${RoomTime.format(window.end)}',
      ),
      _FactRow(label: '团队费用', value: _candidateMoney(candidate.teamCost)),
      for (final entry in names.entries)
        _FactRow(
          label: entry.value,
          value: _candidateMoney(candidate.costs[entry.key]),
        ),
      for (final node in candidate.nodes)
        _FactRow(
          label: node['kind'] == 'transit' ? '交通' : '活动',
          value: _nodeDescription(node),
        ),
      if (score != null)
        _FactRow(
          label: '偏好覆盖',
          value: '群体 ${_coverage(score['group_score'] as num)}'
              ' · 最低 ${_coverage(score['min_member_score'] as num)}',
        ),
      if (memberScores != null)
        for (final entry in names.entries)
          if (memberScores[entry.key] case final Map<String, dynamic> personal)
            _FactRow(label: entry.value, value: _preferenceCoverage(personal)),
      for (final reason in reasons.cast<Map<String, dynamic>>())
        _FactRow(
          label: reason['rule_id'] as String,
          value: reason['message'] as String,
        ),
      for (final field in missing.cast<Map<String, dynamic>>())
        _FactRow(
          label: '待补资料',
          value: [
            if (field['member_id'] case final String id) names[id] ?? id,
            field['field'] as String,
            field['rule_id'] as String,
          ].join(' · '),
        ),
      if (source['note'] case final String note)
        _FactRow(label: '来源', value: note),
      if (retrievedAt != null)
        _FactRow(label: '来源日期', value: RoomTime.format(retrievedAt)),
      if (source['license'] case final String license)
        _FactRow(label: '许可', value: license),
    ];
  }

  Future<void> _confirmReopen(BuildContext context, String batchId) async {
    final accepted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('返回收集偏好？'),
        content: const Text('本轮候选、投票和确认会转为历史。成员可修改偏好后重新发布。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('返回收集'),
          ),
        ],
      ),
    );
    if (accepted == true && context.mounted) {
      await onAction(RoomDecisionAction.reopen, {
        'candidate_batch_id': batchId,
      });
    }
  }
}

String _candidateMoney(int? cents) =>
    cents == null ? '待补' : '¥${_formatCents(cents)}';

String _coverage(num score) => '${(score * 100).toStringAsFixed(1)}%';

String _preferenceCoverage(Map<String, dynamic> score) {
  final coverage = _coverage(score['coverage'] as num);
  if (score['used_neutral_score'] == true) return '$coverage · 默认中性分';
  final hits = _displayTags((score['matched_tags'] as List).cast<String>());
  final misses = _displayTags((score['unmatched_tags'] as List).cast<String>());
  return [
    coverage,
    if (hits.isNotEmpty) '命中 $hits',
    if (misses.isNotEmpty) '未命中 $misses',
  ].join(' · ');
}

String _nodeDescription(Map<String, dynamic> node) {
  final label = node['display_name'] ?? node['place_tag'] ?? node['node_id'];
  final start = node['start'] as String?;
  final end = node['end'] as String?;
  final transport = node['transport'] as String?;
  return [
    if (label != null) label,
    if (transport != null) transportDisplayName(transport),
    if (start != null && end != null)
      '${RoomTime.format(RoomTime.parse(start))}–${RoomTime.format(RoomTime.parse(end))}',
  ].join(' · ');
}
