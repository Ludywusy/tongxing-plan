part of 'online_room.dart';

enum _DraftField {
  general,
  time,
  start,
  end,
  budget,
  transport,
  taboo,
  interest,
  mustVisit
}

typedef _DraftQuestion = ({_DraftField field, String text});

// A time issue may refer to an interval which was withheld from the draft.
// Keep the original ordinal, not the index of a filtered or selected window.
_DraftQuestion _draftQuestion(JsonMap issue) {
  final pointer = issue['field']?.toString() ?? '';
  final parts = pointer.split('/');
  final key = parts.length >= 3 && parts[0].isEmpty && parts[1] == 'fields'
      ? parts[2]
      : '';
  var field = switch (key) {
    'available_windows' => _DraftField.time,
    'budget_cap' || 'budget_basis' => _DraftField.budget,
    'allowed_transport' => _DraftField.transport,
    'taboo_tags' => _DraftField.taboo,
    'interest_tags' => _DraftField.interest,
    'must_visit_tags' => _DraftField.mustVisit,
    _ => _DraftField.general,
  };
  String? label;
  if (field == _DraftField.time &&
      parts.length == 6 &&
      parts[3] == 'value' &&
      RegExp(r'^(0|[1-9][0-9]{0,5})$').hasMatch(parts[4]) &&
      (parts[5] == 'start' || parts[5] == 'end')) {
    final index = int.parse(parts[4]) + 1;
    final start = parts[5] == 'start';
    field = start ? _DraftField.start : _DraftField.end;
    label = start ? '第 $index 段开始时间（最早出发）' : '第 $index 段结束时间（最晚返程）';
  }
  final text = [
    if (label != null) label,
    issue['question'],
    if (issue['evidence'] case final String evidence) '原文：$evidence',
    if (field == _DraftField.transport) '请重新勾选你接受的交通方式。',
    if (issue['options'] case final List options when options.isNotEmpty)
      options
          .map((v) => field == _DraftField.transport
              ? transportDisplayName(v.toString())
              : v.toString())
          .join('、'),
  ].join('　');
  return (field: field, text: text);
}

/// A draft is private to the requesting member and collection round.
class PreferenceDraft {
  PreferenceDraft._(this.values, this._prompts, this.mock);
  final JsonMap values;
  final List<_DraftQuestion> _prompts;
  List<String> get questions => [for (final q in _prompts) q.text];
  final bool mock;

  factory PreferenceDraft.fromResponse(JsonMap json, RoomSnapshot room) {
    final scope = json['context'];
    if (json['schema_version'] != 'preference-draft-v1' ||
        scope?['room_id'] != room.roomId ||
        scope?['member_id'] != room.viewerMemberId ||
        scope?['trip_date'] != room.tripDate ||
        scope?['timezone'] != room.timezone ||
        scope?['collection_round'] != room.collectionRound) {
      throw const FormatException('草稿与当前房间、成员或轮次不符，请刷新后重试。');
    }
    final fields = json['fields'] as JsonMap;
    final draft = json['draft'] as JsonMap;
    final values = <String, dynamic>{
      for (final entry in draft.entries)
        if (fields[entry.key]?['state'] == 'resolved') entry.key: entry.value,
    };
    final basis = values['budget_basis'];
    if (basis?['scope'] != 'per_person' ||
        basis?['includes_transport'] != true) {
      values.remove('budget_cap');
    }
    return PreferenceDraft._(
        values,
        (json['issues'] as List).cast<JsonMap>().map(_draftQuestion).toList(),
        json['extraction']['mode'] == 'mock');
  }
}

class _DraftDialog extends StatefulWidget {
  const _DraftDialog({required this.text, required this.extract});
  final TextEditingController text;
  final Future<PreferenceDraft> Function(String source) extract;
  @override
  State<_DraftDialog> createState() => _DraftDialogState();
}

class _DraftDialogState extends State<_DraftDialog> {
  bool waiting = false;
  PreferenceDraft? draft;
  String? message;
  int windowIndex = 0;

  Future<void> _extract() async {
    final source = widget.text.text.trim();
    if (source.isEmpty || source.runes.length > 2000) {
      setState(() => message = '请填写 1 至 2000 个字。');
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      waiting = true;
      message = null;
      draft = null;
      windowIndex = 0;
    });
    try {
      final result = await widget.extract(source);
      if (mounted && widget.text.text.trim() == source) {
        setState(() => draft = result);
      }
    } on Object catch (error) {
      if (!mounted) return;
      if (error is RoomApiException && error.statusCode == 409) {
        Navigator.pop(context, error);
        return;
      }
      setState(
        () => message = error is RoomApiException
            ? error.displayMessage
            : error is FormatException
                ? error.message
                : '暂时无法生成草稿。请重试或手动填写。',
      );
    } finally {
      if (mounted) setState(() => waiting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final values = draft?.values ?? {};
    final windows =
        (values['available_windows'] as List? ?? []).cast<JsonMap>();
    final allowed = (values['allowed_transport'] as List?)?.cast<String>();
    final taboo = (values['taboo_tags'] as List?)?.cast<String>();
    return AlertDialog(
      scrollable: true,
      title: const Text('用一句话填写偏好'),
      content: SizedBox(
        width: 380,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text('生成草稿时，服务可能把这段话交给配置的模型处理。请勿输入隐私信息。', style: _factLabel),
            const SizedBox(height: 12),
            TextField(
              controller: widget.text,
              enabled: !waiting,
              minLines: 3,
              maxLines: 6,
              onChanged: (_) => setState(() {
                draft = null;
                message = null;
              }),
              decoration: const InputDecoration(
                border: OutlineInputBorder(),
                hintText: '例如：下午一点半到五点，每人预算80元含往返交通，可坐地铁或公交，无禁忌。',
              ),
            ),
            if (waiting) ...[
              const LinearProgressIndicator(),
              const Text('正在整理偏好，可随时取消。'),
            ] else
              OutlinedButton(
                onPressed: _extract,
                child: Text(message == null ? '生成草稿' : '重试'),
              ),
            if (message != null)
              Text(
                message!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            if (draft != null) ...[
              _OnlineSectionTitle(draft!.mock ? '模拟草稿 · 尚未提交' : '模型草稿 · 尚未提交'),
              if (windows.length == 1) Text(_interval(windows.single)),
              if (windows.length > 1) ...[
                const Text('请选择本次提交的时间段'),
                for (final (i, window) in windows.indexed)
                  ChoiceChip(
                    label: Text(_interval(window)),
                    selected: i == windowIndex,
                    onSelected: (_) => setState(() => windowIndex = i),
                  ),
              ],
              if (values['budget_cap'] != null)
                Text('个人含往返上限　${_candidateMoney(values["budget_cap"])}'),
              if (allowed != null)
                Text('交通　${allowed.map(transportDisplayName).join("、")}'),
              if (taboo != null)
                Text('禁忌　${taboo.isEmpty ? "无" : _displayTags(taboo)}'),
              if (values['must_visit_tags'] != null)
                Text(
                  '必去　${_displayTags((values["must_visit_tags"] as List).cast<String>())}',
                ),
              if (values['interest_tags'] != null)
                Text(
                  '兴趣　${_displayTags((values["interest_tags"] as List).cast<String>())}',
                ),
              for (final question in draft!.questions) Text('• $question'),
              const SizedBox(height: 10),
              const Text('使用草稿会替换表单。请补齐缺项，核对后再提交。', style: _factLabel),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(waiting ? '取消' : '手动填写'),
        ),
        if (draft != null)
          FilledButton(
            onPressed: () => Navigator.pop(
              context,
              PreferenceDraft._(
                {
                  ...values,
                  if (windows.isNotEmpty)
                    'available_windows': [windows[windowIndex]],
                },
                draft!._prompts,
                draft!.mock,
              ),
            ),
            child: const Text('使用草稿'),
          ),
      ],
    );
  }
}
