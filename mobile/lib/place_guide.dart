import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'online_room.dart' show JsonMap, transportDisplayName;

class PlaceGuide extends StatefulWidget {
  const PlaceGuide({super.key});
  @override
  State<PlaceGuide> createState() => _PlaceGuideState();
}

class _PlaceGuideState extends State<PlaceGuide> {
  late final _data = Future.wait([
    'poi',
    'travel_times',
    'sources'
  ].map((key) async =>
      jsonDecode(await rootBundle.loadString('assets/$key.json')) as JsonMap));
  String query = '';
  String filter = '全部';

  @override
  Widget build(BuildContext context) => Scaffold(
      appBar: AppBar(title: const Text('兰州地点与交通')),
      body: SafeArea(
          child: FutureBuilder<List<JsonMap>>(
              future: _data,
              builder: (context, snapshot) {
                if (snapshot.hasError) {
                  return const Center(child: Text('地点资料载入失败，请检查安装包。'));
                }
                if (!snapshot.hasData) {
                  return const Center(child: CircularProgressIndicator());
                }
                final docs = snapshot.data!;
                final places = (docs[0]['pois'] as List).cast<JsonMap>();
                final segments = (docs[1]['segments'] as List).cast<JsonMap>();
                final names = {
                  for (final p in [docs[0]['origin'], ...places])
                    p['id']: p['name']
                };
                final sources = {
                  for (final row in docs[2]['sources'])
                    row['id']: row['publisher']
                };
                String label(JsonMap p) =>
                    p['environment'] == 'indoor' ? '室内' : '室外';
                final matches = places
                    .where((p) =>
                        (filter == '全部' || filter == label(p)) &&
                        (p['name'].contains(query) ||
                            p['location'].contains(query)))
                    .toList();
                return Center(
                    child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 680),
                        child: ListView(
                            padding: const EdgeInsets.all(16),
                            children: [
                              Text(
                                  '${places.length} 个地点 · ${segments.length} 条单向路段',
                                  style: const TextStyle(
                                      fontSize: 20,
                                      fontWeight: FontWeight.bold,
                                      color: AppColors.ink)),
                              const SizedBox(height: 6),
                              Text(
                                  '资料核对日期 ${docs[0]['reviewed_on']}。路段耗时和费用仅用于演练，当日开放情况与票价请另行确认。'),
                              const SizedBox(height: 14),
                              TextField(
                                  decoration: const InputDecoration(
                                      prefixIcon: Icon(Icons.search),
                                      hintText: '搜索地点或地址'),
                                  onChanged: (s) =>
                                      setState(() => query = s.trim())),
                              Wrap(spacing: 8, children: [
                                for (final f in ['全部', '室内', '室外'])
                                  ChoiceChip(
                                      label: Text(f),
                                      selected: filter == f,
                                      onSelected: (_) =>
                                          setState(() => filter = f))
                              ]),
                              if (matches.isEmpty)
                                const Padding(
                                    padding: EdgeInsets.all(24),
                                    child: Text('没有匹配的地点，请调整关键词或筛选条件。')),
                              for (final p in matches)
                                Padding(
                                    padding: const EdgeInsets.only(top: 8),
                                    child: AppCard(
                                        padding: EdgeInsets.zero,
                                        child: ExpansionTile(
                                            key: PageStorageKey(p['id']),
                                            title: Text(p['name'],
                                                style: const TextStyle(
                                                    fontSize: 16,
                                                    fontWeight:
                                                        FontWeight.bold)),
                                            subtitle: Text(
                                                '${label(p)} · ${p['location']}'),
                                            expandedCrossAxisAlignment:
                                                CrossAxisAlignment.start,
                                            childrenPadding:
                                                const EdgeInsets.fromLTRB(
                                                    16, 0, 16, 14),
                                            children: [
                                              Text(
                                                  '开放  ${p['opening']['note']}'),
                                              Text(
                                                  '门票  ${p['admission']['note']}'),
                                              if (p['access_note'] != null)
                                                Text('到访  ${p['access_note']}'),
                                              Text(
                                                  '来源  ${(p['source_ids'] as List).map((id) => sources[id] ?? id).join("、")}',
                                                  style: const TextStyle(
                                                      color: AppColors.muted,
                                                      fontSize: 12)),
                                              const Divider(height: 24),
                                              const Text('相关路段 · 模拟估算',
                                                  style: TextStyle(
                                                      fontWeight:
                                                          FontWeight.bold,
                                                      color: AppColors.brand)),
                                              for (final leg in segments.where(
                                                  (l) =>
                                                      l['to_id'] == p['id'] ||
                                                      l['from_id'] == p['id']))
                                                _leg(leg, names),
                                            ]))),
                            ])));
              })));
  Widget _leg(JsonMap leg, Map names) {
    final mock = leg['demonstration'];
    final price = (mock['fare_cents'] / 100).toStringAsFixed(2);
    final unit = mock['fare_basis'] == 'per_person' ? '人' : '组';
    return Padding(
        padding: const EdgeInsets.only(top: 10),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('${names[leg['from_id']]} → ${names[leg['to_id']]}'),
          Text(
              '${transportDisplayName(leg['mode'])} · ${mock['minutes']} 分钟 · ¥$price/$unit',
              style: const TextStyle(color: AppColors.inkSoft)),
        ]));
  }
}
