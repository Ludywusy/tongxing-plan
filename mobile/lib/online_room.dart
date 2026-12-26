import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'app_theme.dart';
import 'plan_scoring.dart';
import 'room_time.dart';
import 'transport_codes.dart';

part 'room_journey.dart';
part 'room_changes.dart';
part 'room_draft.dart';
part 'room_diagnostics.dart';

String _candidateMoney(int? cents) =>
    cents == null ? '待补' : '¥${_formatCents(cents)}';

const _roomServerKey = 'room.server.v101';

class RoomApiException implements Exception {
  const RoomApiException({
    required this.statusCode,
    required this.code,
    required this.message,
    this.details = const {},
  });

  final int statusCode;
  final String code;
  final String message;
  final Map<String, dynamic> details;

  String get displayMessage {
    if (statusCode == 0) return '暂时连不上服务，请检查网络和服务状态后重试。';
    switch (code) {
      case 'MEMBER_TOKEN_INVALID':
        return '本机成员凭证已失效。请联系房间发起人确认服务数据后再恢复。';
      case 'FORBIDDEN':
        return '当前身份无权执行此操作。';
      case 'ROOM_FULL':
        return '房间已满，无法加入。';
      case 'INVALID_PHASE':
        return '房间当前阶段不接受此操作，请刷新房间状态。';
      case 'IDEMPOTENCY_CONFLICT':
        return '重试请求与原操作不一致，请刷新后重新发起操作。';
      case 'INVALID_INPUT':
        final fields = details['fields'];
        if (fields is List && fields.isNotEmpty) {
          final messages = fields
              .whereType<Map>()
              .map((field) => field['message']?.toString())
              .whereType<String>()
              .where((message) => message.isNotEmpty)
              .toSet()
              .toList();
          if (messages.isNotEmpty) return messages.join('；');
        }
        return message;
      default:
        return message;
    }
  }

  @override
  String toString() => displayMessage;
}

class RoomApiClient {
  RoomApiClient({required http.Client client, required this.baseUrl})
      : _client = client;

  final http.Client _client;
  final String baseUrl;

  String get normalizedBaseUrl => normalizeBaseUrl(baseUrl);

  static String normalizeBaseUrl(String value) {
    final uri = Uri.tryParse(value.trim());
    if (uri == null ||
        !uri.hasScheme ||
        !const {'http', 'https'}.contains(uri.scheme) ||
        uri.host.isEmpty ||
        uri.userInfo.isNotEmpty ||
        uri.hasQuery ||
        uri.hasFragment) {
      throw const FormatException('请输入有效的 http 或 https 服务地址。');
    }
    if (uri.scheme == 'http' && !['localhost', '::1'].contains(uri.host)) {
      final octets = uri.host.split('.');
      if (octets.length != 4 ||
          octets.any((s) =>
              !RegExp(r'^(0|[1-9]\d{0,2})$').hasMatch(s) ||
              int.parse(s) > 255) ||
          !(octets[0] == '127' ||
              octets[0] == '10' ||
              (octets[0] == '192' && octets[1] == '168') ||
              (octets[0] == '172' &&
                  int.parse(octets[1]) >= 16 &&
                  int.parse(octets[1]) <= 31))) {
        throw const FormatException('请使用 HTTPS 或可信局域网 IP。');
      }
    }
    var path = uri.path.replaceFirst(RegExp(r'/+$'), '');
    if (!path.endsWith('/api/v0.1')) path = '$path/api/v0.1';
    return uri.replace(path: path, query: null, fragment: null).toString();
  }

  Future<Map<String, dynamic>> createRoom(
    Map<String, dynamic> payload,
    String idempotencyKey,
  ) =>
      _request(
        'POST',
        '/rooms',
        payload: payload,
        idempotencyKey: idempotencyKey,
      );

  Future<Map<String, dynamic>> joinRoom(
    Map<String, dynamic> payload,
    String idempotencyKey,
  ) =>
      _request(
        'POST',
        '/rooms/join',
        payload: payload,
        idempotencyKey: idempotencyKey,
      );

  Future<Map<String, dynamic>> savePreferences(
    String roomId,
    String token,
    Map<String, dynamic> payload,
  ) =>
      _request(
        'PUT',
        '/rooms/${Uri.encodeComponent(roomId)}/preferences/me',
        payload: payload,
        token: token,
      );

  Future<RoomSnapshot> publishCandidates(
    String roomId,
    String token, {
    required int collectionRound,
    required int preferenceRevision,
  }) async =>
      RoomSnapshot.fromJson(
        await _request(
          'POST',
          '/rooms/${Uri.encodeComponent(roomId)}/candidates/publish',
          payload: {
            'collection_round': collectionRound,
            'preference_revision': preferenceRevision,
          },
          token: token,
        ),
      );

  Future<RoomSnapshot> voteCandidate(
    String roomId,
    String token, {
    required String candidateBatchId,
    required String candidateId,
  }) async {
    final body = await _request(
      'PUT',
      '/rooms/${Uri.encodeComponent(roomId)}/votes/me',
      payload: {
        'candidate_batch_id': candidateBatchId,
        'candidate_id': candidateId,
      },
      token: token,
    );
    if (body.containsKey('members') && body.containsKey('room_name')) {
      return RoomSnapshot.fromJson(body);
    }
    return getSnapshot(roomId, token);
  }

  Future<Map<String, dynamic>> selectCandidate(
    String roomId,
    String token, {
    required String candidateBatchId,
    required String candidateId,
    String? expectedPlanVersion,
  }) =>
      _request(
        'POST',
        '/rooms/${Uri.encodeComponent(roomId)}/selection',
        payload: {
          'candidate_batch_id': candidateBatchId,
          'candidate_id': candidateId,
          'expected_plan_version': expectedPlanVersion,
        },
        token: token,
      );

  Future<Map<String, dynamic>> confirmPlan(
    String roomId,
    String token, {
    required String candidateId,
    required String version,
  }) =>
      _request(
        'POST',
        '/rooms/${Uri.encodeComponent(roomId)}/confirmations',
        payload: {
          'candidate_id': candidateId,
          'version': version,
        },
        token: token,
      );

  Future<RoomSnapshot> reopenRoom(
    String roomId,
    String token, {
    required String candidateBatchId,
  }) async {
    final body = await _request(
      'POST',
      '/rooms/${Uri.encodeComponent(roomId)}/reopen',
      payload: {'candidate_batch_id': candidateBatchId},
      token: token,
    );
    if (body.containsKey('members') && body.containsKey('room_name')) {
      return RoomSnapshot.fromJson(body);
    }
    return getSnapshot(roomId, token);
  }

  Future<RoomSnapshot> getSnapshot(String roomId, String token) async =>
      RoomSnapshot.fromJson(
        await _request(
          'GET',
          '/rooms/${Uri.encodeComponent(roomId)}',
          token: token,
        ),
      );

  Future<JsonMap> postRoom(
          RoomIdentity identity, RoomOperation op, JsonMap payload) =>
      _request(
          'POST', '/rooms/${Uri.encodeComponent(identity.roomId)}/${op.path}',
          payload: payload, token: identity.memberToken);

  Future<Map<String, dynamic>> _request(
    String method,
    String path, {
    Map<String, dynamic>? payload,
    String? token,
    String? idempotencyKey,
  }) async {
    final normalized = normalizeBaseUrl(baseUrl);
    final request = http.Request(
      method,
      Uri.parse('$normalized${path.startsWith('/') ? path : '/$path'}'),
    )
      ..followRedirects = false
      ..headers['Accept'] = 'application/json';
    if (payload != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(payload);
    }
    if (token != null) request.headers['Authorization'] = 'Bearer $token';
    if (idempotencyKey != null) {
      request.headers['Idempotency-Key'] = idempotencyKey;
    }

    try {
      final streamed = await _client
          .send(request)
          .timeout(Duration(seconds: path.endsWith('/extract') ? 25 : 15));
      final response = await http.Response.fromStream(
        streamed,
      ).timeout(const Duration(seconds: 15));
      dynamic decoded;
      try {
        decoded = jsonDecode(utf8.decode(response.bodyBytes));
      } on FormatException {
        throw RoomApiException(
          statusCode: response.statusCode,
          code: 'INVALID_RESPONSE',
          message: '服务返回的数据无法读取。',
        );
      }
      if (decoded is! Map) {
        throw RoomApiException(
          statusCode: response.statusCode,
          code: 'INVALID_RESPONSE',
          message: '服务返回了不符合契约的数据。',
        );
      }
      final body = Map<String, dynamic>.from(decoded);
      if (response.statusCode < 200 || response.statusCode >= 300) {
        final error = body['error'];
        final errorMap =
            error is Map ? Map<String, dynamic>.from(error) : const {};
        final rawDetails = errorMap['details'];
        throw RoomApiException(
          statusCode: response.statusCode,
          code: errorMap['code']?.toString() ?? 'HTTP_ERROR',
          message: errorMap['message']?.toString() ?? '请求未完成。',
          details: rawDetails is Map
              ? Map<String, dynamic>.from(rawDetails)
              : const {},
        );
      }
      return body;
    } on TimeoutException {
      throw const RoomApiException(
        statusCode: 0,
        code: 'TIMEOUT',
        message: '请求超时。',
      );
    } on http.ClientException {
      throw const RoomApiException(
        statusCode: 0,
        code: 'NETWORK_ERROR',
        message: '网络连接失败。',
      );
    }
  }
}

class RoomIdentity {
  const RoomIdentity({
    required this.roomId,
    required this.memberId,
    required this.displayName,
    required this.role,
    required this.memberToken,
    this.inviteCode,
    this.tripDate,
  });

  final String roomId;
  final String memberId;
  final String displayName;
  final String role;
  final String memberToken;
  final String? inviteCode;
  final String? tripDate;

  factory RoomIdentity.fromResponse(
    Map<String, dynamic> json, {
    String? tripDate,
  }) {
    final member = Map<String, dynamic>.from(json['member'] as Map);
    return RoomIdentity(
      roomId: json['room_id'] as String,
      memberId: member['member_id'] as String,
      displayName: member['display_name'] as String,
      role: member['role'] as String,
      memberToken: json['member_token'] as String,
      inviteCode: json['invite_code'] as String?,
      tripDate: tripDate,
    );
  }

  factory RoomIdentity.fromJson(Map<String, dynamic> json) => RoomIdentity(
        roomId: json['room_id'] as String,
        memberId: json['member_id'] as String,
        displayName: json['display_name'] as String,
        role: json['role'] as String,
        memberToken: json['member_token'] as String,
        inviteCode: json['invite_code'] as String?,
        tripDate: json['trip_date'] as String?,
      );

  Map<String, dynamic> toJson() => {
        'room_id': roomId,
        'member_id': memberId,
        'display_name': displayName,
        'role': role,
        'member_token': memberToken,
        'invite_code': inviteCode,
        'trip_date': tripDate,
      };
}

class PendingRoomOperation {
  const PendingRoomOperation({
    required this.kind,
    required this.key,
    required this.payload,
  });

  final String kind;
  final String key;
  final Map<String, dynamic> payload;

  factory PendingRoomOperation.fromJson(Map<String, dynamic> json) =>
      PendingRoomOperation(
        kind: json['kind'] as String,
        key: json['key'] as String,
        payload: Map<String, dynamic>.from(json['payload'] as Map),
      );

  Map<String, dynamic> toJson() => {
        'kind': kind,
        'key': key,
        'payload': payload,
      };

  bool matches(String requestedKind, Map<String, dynamic> requestedPayload) =>
      kind == requestedKind &&
      jsonEncode(payload) == jsonEncode(requestedPayload);
}

abstract interface class RoomIdentityStore {
  Future<RoomIdentity?> loadIdentity();
  Future<void> saveIdentity(RoomIdentity identity);
  Future<void> clearIdentity();
  Future<PendingRoomOperation?> loadPendingOperation();
  Future<void> savePendingOperation(PendingRoomOperation operation);
  Future<void> clearPendingOperation();
  Future<Map<String, dynamic>?> loadPreferenceDraft(RoomIdentity identity);
  Future<void> savePreferenceDraft(
    RoomIdentity identity,
    Map<String, dynamic> payload,
  );
}

class SharedPreferencesRoomIdentityStore implements RoomIdentityStore {
  SharedPreferencesRoomIdentityStore(this._preferences);

  static const _identityKey = 'room.identity.v1';
  static const _pendingKey = 'room.pending-operation.v1';
  final SharedPreferences _preferences;

  static Future<SharedPreferencesRoomIdentityStore> create() async =>
      SharedPreferencesRoomIdentityStore(await SharedPreferences.getInstance());

  RoomIdentity? _readIdentity() {
    final raw = _preferences.getString(_identityKey);
    if (raw == null) return null;
    try {
      return RoomIdentity.fromJson(
        Map<String, dynamic>.from(jsonDecode(raw) as Map),
      );
    } on Object {
      return null;
    }
  }

  Future<void> _remove(String key) async {
    try {
      if (!await _preferences.remove(key)) {
        throw StateError('本机信息未完全清除，请重试。');
      }
    } on Object {
      // A failed platform write may already have changed the in-memory cache.
      await _preferences.reload();
      rethrow;
    }
  }

  @override
  Future<RoomIdentity?> loadIdentity() async {
    final identity = _readIdentity();
    if (identity == null && _preferences.containsKey(_identityKey)) {
      await _remove(_identityKey);
    }
    return identity;
  }

  @override
  Future<void> saveIdentity(RoomIdentity identity) async {
    await _preferences.setString(_identityKey, jsonEncode(identity.toJson()));
  }

  @override
  Future<void> clearIdentity() async {
    final current = _readIdentity();
    if (current != null) {
      // The user confirmed removal of this identity's draft and this room's
      // local extras. Other rooms and the explicitly saved endpoint stay put.
      await _remove(_draftKey(current));
      for (final part in ['messages', 'contingency', 'settings']) {
        await _remove('room.$part.v1.${current.roomId}');
      }
    }
    await _remove(_identityKey);
  }

  @override
  Future<PendingRoomOperation?> loadPendingOperation() async {
    final raw = _preferences.getString(_pendingKey);
    if (raw == null) return null;
    try {
      return PendingRoomOperation.fromJson(
        Map<String, dynamic>.from(jsonDecode(raw) as Map),
      );
    } on Object {
      await clearPendingOperation();
      return null;
    }
  }

  @override
  Future<void> savePendingOperation(PendingRoomOperation operation) async {
    await _preferences.setString(_pendingKey, jsonEncode(operation.toJson()));
  }

  @override
  Future<void> clearPendingOperation() async {
    await _remove(_pendingKey);
  }

  String _draftKey(RoomIdentity identity) =>
      'room.preferences.v1.${identity.roomId}.${identity.memberId}';

  @override
  Future<Map<String, dynamic>?> loadPreferenceDraft(
    RoomIdentity identity,
  ) async {
    final raw = _preferences.getString(_draftKey(identity));
    if (raw == null) return null;
    try {
      return Map<String, dynamic>.from(jsonDecode(raw) as Map);
    } on FormatException {
      return null;
    }
  }

  @override
  Future<void> savePreferenceDraft(
    RoomIdentity identity,
    Map<String, dynamic> payload,
  ) async {
    await _preferences.setString(_draftKey(identity), jsonEncode(payload));
  }
}

/// Persists client-side room extras (negotiation comments, contingency state, checklist).
class _OnlineRoomLocalExtras {
  static Future<SharedPreferences?> _prefs() async {
    try {
      return await SharedPreferences.getInstance();
    } on Object {
      return null;
    }
  }

  static Future<List<NegotiationMessage>> loadMessages(String roomId) async {
    final prefs = await _prefs();
    final raw = prefs?.getString('room.messages.v1.$roomId');
    if (raw == null) return [];
    try {
      final list = jsonDecode(raw) as List;
      return list
          .whereType<Map>()
          .map((e) => NegotiationMessage.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } on Object {
      return [];
    }
  }

  static Future<void> saveMessages(
    String roomId,
    List<NegotiationMessage> messages,
  ) async {
    final prefs = await _prefs();
    await prefs?.setString(
      'room.messages.v1.$roomId',
      jsonEncode(messages.map((e) => e.toJson()).toList()),
    );
  }

  static Future<Map<String, dynamic>?> loadContingency(String roomId) async {
    final prefs = await _prefs();
    final raw = prefs?.getString('room.contingency.v1.$roomId');
    if (raw == null) return null;
    try {
      return Map<String, dynamic>.from(jsonDecode(raw) as Map);
    } on Object {
      return null;
    }
  }

  static Future<void> saveContingency(
    String roomId,
    Map<String, dynamic>? state,
  ) async {
    final prefs = await _prefs();
    if (state == null) {
      await prefs?.remove('room.contingency.v1.$roomId');
    } else {
      await prefs?.setString('room.contingency.v1.$roomId', jsonEncode(state));
    }
  }

  static Future<Map<String, dynamic>?> loadRoomSettings(String roomId) async {
    final prefs = await _prefs();
    final raw = prefs?.getString('room.settings.v1.$roomId');
    if (raw == null) return null;
    try {
      return Map<String, dynamic>.from(jsonDecode(raw) as Map);
    } on Object {
      return null;
    }
  }

  static Future<void> saveRoomSettings(
    String roomId,
    Map<String, dynamic> settings,
  ) async {
    final prefs = await _prefs();
    await prefs?.setString('room.settings.v1.$roomId', jsonEncode(settings));
  }
}

class RoomRepository {
  RoomRepository({required this.api, required this.store});

  final RoomApiClient api;
  final RoomIdentityStore store;

  Future<RoomIdentity> createRoom(Map<String, dynamic> payload) async =>
      _beginOrResume('create', payload);

  Future<RoomIdentity> joinRoom(Map<String, dynamic> payload) async =>
      _beginOrResume('join', payload);

  Future<RoomIdentity> retryPendingOperation() async {
    final pending = await store.loadPendingOperation();
    if (pending == null) throw StateError('没有待重试的建房或加入操作。');
    return _sendPending(pending);
  }

  Future<RoomIdentity> _beginOrResume(
    String kind,
    Map<String, dynamic> payload,
  ) async {
    final pending = await store.loadPendingOperation();
    if (pending != null && !pending.matches(kind, payload)) {
      throw StateError('上次建房或加入尚未确认结果，请先用原请求重试。');
    }
    final operation = pending ??
        PendingRoomOperation(
          kind: kind,
          key: _newIdempotencyKey(),
          payload: Map<String, dynamic>.from(payload),
        );
    if (pending == null) {
      await store.savePendingOperation(operation);
    }
    return _sendPending(operation);
  }

  Future<RoomIdentity> _sendPending(PendingRoomOperation operation) async {
    try {
      final response = operation.kind == 'create'
          ? await api.createRoom(operation.payload, operation.key)
          : await api.joinRoom(operation.payload, operation.key);
      final identity = RoomIdentity.fromResponse(
        response,
        tripDate: operation.payload['trip_date'] as String?,
      );
      await store.saveIdentity(identity);
      await store.clearPendingOperation();
      return identity;
    } on RoomApiException catch (error) {
      if (error.statusCode >= 400 && error.statusCode < 500) {
        await store.clearPendingOperation();
      }
      rethrow;
    }
  }

  Future<Map<String, dynamic>> savePreferences(
    RoomIdentity identity,
    Map<String, dynamic> payload,
  ) async {
    await store.savePreferenceDraft(identity, payload);
    return api.savePreferences(identity.roomId, identity.memberToken, payload);
  }

  Future<RoomSnapshot> refresh(RoomIdentity identity) async {
    return api.getSnapshot(identity.roomId, identity.memberToken);
  }
}

String _newIdempotencyKey() {
  final random = Random.secure();
  final bytes = List<int>.generate(16, (_) => random.nextInt(256));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  final hex =
      bytes.map((byte) => byte.toRadixString(16).padLeft(2, '0')).join();
  return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-'
      '${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
}

class CandidateBatchInfo {
  const CandidateBatchInfo({
    required this.candidateBatchId,
    required this.preferenceRevision,
    required this.feasibleCount,
    this.summaryMessage,
    this.datasetVersion,
    this.plannerVersion,
  });

  final String candidateBatchId;
  final int preferenceRevision;
  final int feasibleCount;
  final String? summaryMessage;
  final String? datasetVersion;
  final String? plannerVersion;

  factory CandidateBatchInfo.fromJson(Map<String, dynamic> json) =>
      CandidateBatchInfo(
        candidateBatchId: json['candidate_batch_id'] as String,
        preferenceRevision: json['preference_revision'] as int? ?? 0,
        feasibleCount: json['feasible_count'] as int? ?? 0,
        summaryMessage: json['summary_message'] as String?,
        datasetVersion: json['dataset_version'] as String?,
        plannerVersion: json['planner_version'] as String?,
      );
}

class VotingProgressInfo {
  const VotingProgressInfo({
    required this.status,
    required this.votedCount,
    required this.requiredCount,
    required this.counts,
    this.myCandidateId,
    this.recommendedCandidateId,
  });

  final String status;
  final int votedCount;
  final int requiredCount;
  final Map<String, int> counts;
  final String? myCandidateId;
  final String? recommendedCandidateId;

  factory VotingProgressInfo.fromJson(Map<String, dynamic> json) {
    final rawCounts = json['counts'];
    final counts = <String, int>{};
    if (rawCounts is Map) {
      for (final entry in rawCounts.entries) {
        if (entry.value is int) {
          counts[entry.key.toString()] = entry.value as int;
        }
      }
    }
    return VotingProgressInfo(
      status: json['status'] as String? ?? 'unavailable',
      votedCount: json['voted_count'] as int? ?? 0,
      requiredCount: json['required_count'] as int? ?? 4,
      counts: counts,
      myCandidateId: json['my_candidate_id'] as String?,
      recommendedCandidateId: json['recommended_candidate_id'] as String?,
    );
  }
}

class PlanReferenceInfo {
  const PlanReferenceInfo({required this.candidateId, required this.version});

  final String candidateId;
  final String version;

  factory PlanReferenceInfo.fromJson(Map<String, dynamic> json) =>
      PlanReferenceInfo(
        candidateId: json['candidate_id'] as String,
        version: json['version'] as String,
      );
}

class ConfirmationProgressInfo {
  const ConfirmationProgressInfo({
    required this.confirmedMemberIds,
    required this.requiredCount,
  });

  final List<String> confirmedMemberIds;
  final int requiredCount;

  factory ConfirmationProgressInfo.fromJson(Map<String, dynamic> json) =>
      ConfirmationProgressInfo(
        confirmedMemberIds:
            (json['confirmed_member_ids'] as List? ?? const []).cast<String>(),
        requiredCount: json['required_count'] as int? ?? 4,
      );
}

class RoomSnapshot {
  const RoomSnapshot({
    required this.roomId,
    required this.roomName,
    required this.tripDate,
    required this.timezone,
    required this.phase,
    required this.capacity,
    required this.organizerMemberId,
    required this.viewerMemberId,
    required this.members,
    required this.submittedCount,
    required this.requiredCount,
    required this.summary,
    this.collectionRound = 1,
    this.preferenceRevision = 0,
    this.candidates = const [],
    this.candidateBatch,
    this.voting,
    this.selectedPlan,
    this.lockedPlan,
    this.activePlan,
    this.confirmationProgress,
    this.pendingChange,
    this.execution,
  });

  final String roomId;
  final String roomName;
  final String tripDate;
  final String timezone;
  final String phase;
  final int capacity;
  final String organizerMemberId;
  final String viewerMemberId;
  final List<RoomMember> members;
  final int submittedCount;
  final int requiredCount;
  final RoomSummary? summary;
  final int collectionRound;
  final int preferenceRevision;
  final List<Map<String, dynamic>> candidates;
  final CandidateBatchInfo? candidateBatch;
  final VotingProgressInfo? voting;
  final PlanReferenceInfo? selectedPlan;
  final PlanReferenceInfo? lockedPlan;
  final Map<String, dynamic>? activePlan;
  final ConfirmationProgressInfo? confirmationProgress;
  final Map<String, dynamic>? pendingChange;
  final RoomExecution? execution;

  factory RoomSnapshot.fromJson(Map<String, dynamic> json) {
    final progress = Map<String, dynamic>.from(
      json['submission_progress'] as Map,
    );
    final summary = json['summary'];
    final batch = json['candidate_batch'];
    final voting = json['voting'];
    final selectedPlan = json['selected_plan'];
    final lockedPlan = json['locked_plan'];
    final activePlan = json['active_plan'];
    final confirmationProgress = json['confirmation_progress'];
    final pendingChange = json['pending_change'];
    return RoomSnapshot(
      roomId: json['room_id'] as String,
      roomName: json['room_name'] as String,
      tripDate: json['trip_date'] as String,
      timezone: json['timezone'] as String,
      phase: json['phase'] as String,
      capacity: json['capacity'] as int,
      organizerMemberId: json['organizer_member_id'] as String,
      viewerMemberId: json['viewer_member_id'] as String,
      members: (json['members'] as List)
          .map(
            (member) =>
                RoomMember.fromJson(Map<String, dynamic>.from(member as Map)),
          )
          .toList(),
      submittedCount: progress['submitted_count'] as int,
      requiredCount: progress['required_count'] as int,
      summary: summary is Map
          ? RoomSummary.fromJson(Map<String, dynamic>.from(summary))
          : null,
      collectionRound: json['collection_round'] as int? ?? 1,
      preferenceRevision: json['preference_revision'] as int? ?? 0,
      candidates: (json['candidates'] as List? ?? const [])
          .whereType<Map>()
          .map((candidate) => Map<String, dynamic>.from(candidate))
          .toList(),
      candidateBatch: batch is Map
          ? CandidateBatchInfo.fromJson(Map<String, dynamic>.from(batch))
          : null,
      voting: voting is Map
          ? VotingProgressInfo.fromJson(Map<String, dynamic>.from(voting))
          : null,
      selectedPlan: selectedPlan is Map
          ? PlanReferenceInfo.fromJson(Map<String, dynamic>.from(selectedPlan))
          : null,
      lockedPlan: lockedPlan is Map
          ? PlanReferenceInfo.fromJson(Map<String, dynamic>.from(lockedPlan))
          : null,
      activePlan:
          activePlan is Map ? Map<String, dynamic>.from(activePlan) : null,
      confirmationProgress: confirmationProgress is Map
          ? ConfirmationProgressInfo.fromJson(
              Map<String, dynamic>.from(confirmationProgress),
            )
          : null,
      execution: RoomExecution.fromSnapshot(json),
      pendingChange: pendingChange is Map
          ? Map<String, dynamic>.from(pendingChange)
          : null,
    );
  }
}

class RoomMember {
  const RoomMember({
    required this.memberId,
    required this.displayName,
    required this.role,
    required this.submissionStatus,
  });

  final String memberId;
  final String displayName;
  final String role;
  final String submissionStatus;

  factory RoomMember.fromJson(Map<String, dynamic> json) => RoomMember(
        memberId: json['member_id'] as String,
        displayName: json['display_name'] as String,
        role: json['role'] as String,
        submissionStatus: json['submission_status'] as String,
      );
}

class RoomSummary {
  const RoomSummary({
    required this.commonWindows,
    required this.commonTransports,
    required this.minimumBudgetCents,
  });

  final List<RoomTimeWindow> commonWindows;
  final List<String> commonTransports;
  final int minimumBudgetCents;

  factory RoomSummary.fromJson(Map<String, dynamic> json) => RoomSummary(
        commonWindows: (json['common_windows'] as List)
            .map(
              (window) => RoomTimeWindow.fromJson(
                  Map<String, dynamic>.from(window as Map)),
            )
            .toList(),
        commonTransports: TransportCodes.normalizeAll(
          (json['common_allowed_transport'] as List).cast<String>(),
        ),
        minimumBudgetCents: json['min_budget_cap'] as int,
      );
}

class RoomTimeWindow {
  const RoomTimeWindow({required this.start, required this.end});

  final DateTime start;
  final DateTime end;

  factory RoomTimeWindow.fromJson(Map<String, dynamic> json) => RoomTimeWindow(
        start: RoomTime.parse(json['start'] as String),
        end: RoomTime.parse(json['end'] as String),
      );
}

int? parseYuanToCents(String value) {
  final normalized = value.trim();
  final match = RegExp(r'^(\d+)(?:\.(\d{1,2}))?$').firstMatch(normalized);
  if (match == null) return null;
  final yuan = int.tryParse(match.group(1)!);
  if (yuan == null) return null;
  final fraction = (match.group(2) ?? '').padRight(2, '0');
  final cents = int.parse(fraction.isEmpty ? '0' : fraction);
  if (yuan > (0x7fffffff - cents) ~/ 100) return null;
  return yuan * 100 + cents;
}

String transportDisplayName(String code) => switch (code) {
      'metro' => '地铁',
      'bus' => '公交',
      'taxi' => '打车',
      'walk' => '步行',
      'bicycle' => '自行车',
      _ => code,
    };

const _preferenceTagAliases = {
  '摄影': 'photo',
  '拍照': 'photo',
  '电影': 'movie',
  '看电影': 'movie',
  '购物': 'shopping',
  '逛街': 'shopping',
  '户外': 'outdoor',
  '户外活动': 'outdoor',
  '展览': 'exhibition',
  '博物馆': 'museum',
  '手作': 'craft',
  '商场': 'mall',
  '黄河': 'yellow_river',
  '黄河边': 'yellow_river',
  '摄影体验馆': 'photo_studio',
  '户外广场': 'plaza',
  '展览馆': 'gallery',
  '图书馆': 'library',
  '主题公园': 'theme_park',
  '地标': 'landmark',
  '地标建筑': 'landmark',
  '室内': 'indoor',
  '书店': 'bookstore',
  '公园': 'park',
};

List<String> _parseTags(String text) => text
    .split(RegExp(r'[,，、]'))
    .map((value) => value.trim())
    .where((value) => value.isNotEmpty)
    .map((value) => _preferenceTagAliases[value] ?? value)
    .toSet()
    .toList();

String _displayTags(Iterable<String> tags) => tags.map((tag) {
      for (final alias in _preferenceTagAliases.entries) {
        if (alias.value == tag) return alias.key;
      }
      return tag;
    }).join('、');

enum _OnlineCandidateFilter { all, feasible, indoor }

enum _OnlineCandidateSort { scoreDesc, original, votesDesc, costAsc }

class OnlineRoomPage extends StatefulWidget {
  const OnlineRoomPage({this.store, this.httpClient, super.key});

  final RoomIdentityStore? store;
  final http.Client? httpClient;

  @override
  State<OnlineRoomPage> createState() => _OnlineRoomPageState();
}

class _OnlineRoomPageState extends State<OnlineRoomPage>
    with WidgetsBindingObserver {
  final _draftText = TextEditingController();
  final _mustVisit = TextEditingController();
  List<_DraftQuestion> _questions = [];
  bool _foreground = true;
  String _server = '';

  Future<void> _chooseServer() async {
    if (_busy || _identity != null || _pendingOperation != null) return;
    var input = _server;
    String? message;
    final chosen = await showDialog<String>(
        context: context,
        builder: (dialog) => StatefulBuilder(
            builder: (context, update) => AlertDialog(
                  scrollable: true,
                  title: const Text('房间服务设置'),
                  content: Column(mainAxisSize: MainAxisSize.min, children: [
                    const Text('请使用主持人提供的测试地址。四人须连接同一服务。局域网地址仅限可信测试网络，不要填入邀请码或密钥。'),
                    const SizedBox(height: 14),
                    TextFormField(
                        initialValue: input,
                        onChanged: (value) => input = value,
                        keyboardType: TextInputType.url,
                        decoration: InputDecoration(
                            labelText: '服务地址',
                            errorText: message,
                            errorMaxLines: 3)),
                  ]),
                  actions: [
                    TextButton(
                        onPressed: () => Navigator.pop(dialog),
                        child: const Text('取消')),
                    if (_server.isNotEmpty)
                      TextButton(
                          onPressed: () => Navigator.pop(dialog, ''),
                          child: const Text('清除地址')),
                    FilledButton(
                        onPressed: () {
                          try {
                            Navigator.pop(
                                dialog, RoomApiClient.normalizeBaseUrl(input));
                          } on FormatException catch (e) {
                            update(() => message = e.message);
                          }
                        },
                        child: const Text('保存')),
                  ],
                )));
    if (chosen == null ||
        !mounted ||
        _busy ||
        _identity != null ||
        _pendingOperation != null) {
      return;
    }
    setState(() => _busy = true);
    try {
      final prefs = await SharedPreferences.getInstance();
      final saved = chosen.isEmpty
          ? await prefs.remove(_roomServerKey)
          : await prefs.setString(_roomServerKey, chosen);
      if (!saved) {
        throw StateError('服务地址保存失败');
      }
      if (mounted) {
        setState(() {
          _server = chosen;
          _notice = chosen.isEmpty ? '已清除地址，请重新设置。' : '已保存房间服务地址。';
          _error = null;
        });
      }
    } on Object catch (e) {
      _reportError(e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  bool get _blocked => _busy || _refreshing || _snapshotStale;

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    if (_foreground && _canSync) unawaited(_refresh(showSpinner: false));
  }

  bool get _canSync =>
      mounted &&
      _server.isNotEmpty &&
      !_initializing &&
      _identity != null &&
      _foreground &&
      !_busy &&
      !_refreshing &&
      ModalRoute.isCurrentOf(context) == true;

  late final http.Client _httpClient = widget.httpClient ?? http.Client();
  late final bool _ownsHttpClient = widget.httpClient == null;
  RoomIdentityStore? _store;
  RoomIdentity? _identity;
  PendingRoomOperation? _pendingOperation;
  RoomSnapshot? _snapshot;
  bool _initializing = true;
  bool _busy = false;
  bool _refreshing = false;
  bool _snapshotStale = false;
  bool _draftTouched = false;
  bool _joiningMode = false;
  bool _autoSync = false;
  int _tab = 0;
  Timer? _autoSyncTimer;
  Map<String, dynamic> _restoredPreferencePayload = {};
  String? _error;
  String? _notice;

  // Candidate UI state
  _OnlineCandidateFilter _candidateFilter = _OnlineCandidateFilter.all;
  _OnlineCandidateSort _candidateSort = _OnlineCandidateSort.original;
  final Set<String> _expandedCandidateIds = {};

  // Unlimited-capacity & auto-regeneration state (v1.0)
  bool _unlimitedMembers = true;
  int? _customCapacityLimit;
  bool _autoGenerateCandidates = true;
  int? _lastSeenPreferenceRevision;
  List<Map<String, dynamic>> _autoCandidates = const [];
  int _autoGenSequence = 0;
  String? _autoGenBanner;
  final Map<String, String> _localVotes = {};
  PlanReferenceInfo? _localSelectedPlan;
  final Set<String> _localConfirmedIds = {};

  // Negotiation board state
  List<NegotiationMessage> _messages = [];
  String _messageTopic = '时间协商';
  final _messageController = TextEditingController();

  // Online Contingency & Execution Toolbox state
  EmergencyScenario _selectedScenario = EmergencyScenario.rain;
  EmergencyPreview? _pendingEmergency;
  List<Map<String, dynamic>> _overrideNodes = [];
  Map<String, int> _overrideCosts = {};
  String? _contingencyBaseCandidateId;
  int _contingencyBumpCount = 0;
  final List<String> _emergencyAuditLog = [];
  final Set<String> _checkedInNodeIds = {};
  static const _defaultChecklist = <String, bool>{
    '地铁/公交乘车码': false,
    '学生证或展馆预约凭证': false,
    '充电宝与数据线': false,
    '晴雨伞/防风外套': false,
    '饮用水与纸巾': false,
  };
  final _checklist = Map<String, bool>.of(_defaultChecklist);
  final _checklistController = TextEditingController();

  static const _defaultRoomName = '兰州半日游';
  final _roomNameController = TextEditingController(text: _defaultRoomName);
  final _displayNameController = TextEditingController();
  final _inviteController = TextEditingController();
  final _budgetController = TextEditingController(text: '80');
  final _tabooController = TextEditingController();
  final _interestController = TextEditingController();
  DateTime _tripDate = RoomTime.toWallTime(DateTime.now());
  DateTime? _startAt;
  DateTime? _endAt;
  final Set<String> _selectedTransport = {};
  bool _noTaboosConfirmed = false;

  RoomRepository get _repository => RoomRepository(
        api: RoomApiClient(client: _httpClient, baseUrl: _server),
        store: _store!,
      );

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _initialize();
  }

  Future<void> _initialize() async {
    try {
      _store =
          widget.store ?? await SharedPreferencesRoomIdentityStore.create();
      final prefs = await SharedPreferences.getInstance();
      _identity = await _store!.loadIdentity();
      _pendingOperation = await _store!.loadPendingOperation();
      final stored = prefs.getString(_roomServerKey) ?? '';
      if (stored.isNotEmpty) {
        _server = RoomApiClient.normalizeBaseUrl(stored);
      } else if (_identity != null || _pendingOperation != null) {
        _error = '原服务地址缺失，已停止同步。请先核对本机身份，不要把原凭证用于其他服务。';
      }
      if (_identity?.tripDate != null) {
        final date = DateTime.tryParse(_identity!.tripDate!);
        if (date != null) _tripDate = date;
      }
      _resetPreferenceDraft();
      if (_identity != null) {
        final draft = await _store!.loadPreferenceDraft(_identity!);
        if (draft != null) _restorePreferenceDraft(draft);
        await _loadRoomExtras(_identity!.roomId);
      }
    } on Object catch (error) {
      _error = _friendlyError(error);
    } finally {
      if (mounted) setState(() => _initializing = false);
    }
    if (_identity != null && _server.isNotEmpty) {
      await _refresh(showSpinner: false);
    }
  }

  Future<void> _loadRoomExtras(String roomId) async {
    final msgs = await _OnlineRoomLocalExtras.loadMessages(roomId);
    final contingency = await _OnlineRoomLocalExtras.loadContingency(roomId);
    final roomSettings = await _OnlineRoomLocalExtras.loadRoomSettings(roomId);
    if (!mounted) return;
    setState(() {
      _messages = msgs;
      if (roomSettings != null) {
        _unlimitedMembers = roomSettings['unlimited_members'] == true;
        final cap = roomSettings['capacity_limit'];
        _customCapacityLimit = cap is int ? cap : null;
      } else {
        _unlimitedMembers = false;
        _customCapacityLimit = null;
      }
      if (contingency != null) {
        _contingencyBaseCandidateId = contingency['candidate_id'] as String?;
        _contingencyBumpCount = contingency['bump'] as int? ?? 0;
        _overrideNodes = (contingency['nodes'] as List? ?? const [])
            .whereType<Map>()
            .map((e) => Map<String, dynamic>.from(e))
            .toList();
        _overrideCosts = Map<String, int>.from(
          contingency['costs'] as Map? ?? const {},
        );
        _emergencyAuditLog
          ..clear()
          ..addAll((contingency['audit'] as List? ?? const []).cast<String>());
      }
    });
  }

  @override
  void dispose() {
    _autoSyncTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    _draftText.dispose();
    _mustVisit.dispose();
    _roomNameController.dispose();
    _displayNameController.dispose();
    _inviteController.dispose();
    _budgetController.dispose();
    _tabooController.dispose();
    _interestController.dispose();
    _messageController.dispose();
    _checklistController.dispose();
    if (_ownsHttpClient) _httpClient.close();
    super.dispose();
  }

  void _toggleAutoSync(bool enabled) {
    _autoSyncTimer?.cancel();
    _autoSyncTimer = null;
    setState(() => _autoSync = enabled);
    if (enabled && _identity != null) {
      _autoSyncTimer = Timer.periodic(const Duration(seconds: 15), (_) {
        if (_canSync && !_snapshotStale) {
          _refresh(showSpinner: false);
        }
      });
    }
  }

  void _resetPreferenceDraft() {
    final date = _identity?.tripDate != null
        ? DateTime.tryParse(_identity!.tripDate!) ??
            RoomTime.toWallTime(DateTime.now())
        : _tripDate;
    _tripDate = date;
    final isRehearsal = _dateOnly(date) == '2026-12-05';
    _startAt = RoomTime.fromWallTime(
      DateTime.utc(date.year, date.month, date.day, 13, isRehearsal ? 30 : 0),
    );
    _endAt = RoomTime.fromWallTime(
      DateTime.utc(date.year, date.month, date.day, 17, isRehearsal ? 0 : 30),
    );
    _selectedTransport.clear();
    _noTaboosConfirmed = false;
    _tabooController.clear();
    _interestController.clear();
    _budgetController.text = isRehearsal ? '' : '80';
    _draftTouched = false;
    _restoredPreferencePayload = {};
    _mustVisit.clear();
    _draftText.clear();
    _questions = [];
  }

  void _restorePreferenceDraft(Map<String, dynamic> payload) {
    final windows = payload['available_windows'] as List;
    final first = windows.first as Map;
    _startAt = RoomTime.parse(first['start'] as String);
    _endAt = RoomTime.parse(first['end'] as String);
    _budgetController.text = _formatCents(payload['budget_cap'] as int);
    _selectedTransport.addAll(
      TransportCodes.normalizeAll(
        (payload['allowed_transport'] as List).cast<String>(),
      ),
    );
    final taboos = (payload['taboo_tags'] as List).cast<String>();
    _noTaboosConfirmed = taboos.isEmpty;
    _tabooController.text = _displayTags(taboos);
    _interestController.text = _displayTags(
      (payload['interest_tags'] as List? ?? []).cast<String>(),
    );
    _mustVisit.text = _displayTags(
        (payload['must_visit_tags'] as List? ?? []).cast<String>());
    _restoredPreferencePayload = payload;
    _draftTouched = true;
  }

  Future<void> _chooseTripDate() async {
    final date = await showDatePicker(
      context: context,
      initialDate: DateTime(_tripDate.year, _tripDate.month, _tripDate.day),
      firstDate: DateTime(2020),
      lastDate: DateTime(2035, 12, 31),
      helpText: '选择出行日期',
    );
    if (date != null && mounted) {
      setState(() {
        _draftTouched = true;
        _tripDate = date;
      });
    }
  }

  Future<void> _chooseRoomTime(bool isStart) async {
    final current = isStart ? _startAt : _endAt;
    final initial = RoomTime.toWallTime(
      current ??
          RoomTime.fromWallTime(
            DateTime.utc(
              _tripDate.year,
              _tripDate.month,
              _tripDate.day,
              isStart ? 13 : 17,
            ),
          ),
    );
    final date = await showDatePicker(
      context: context,
      initialDate: DateTime(initial.year, initial.month, initial.day),
      firstDate: DateTime(2020),
      lastDate: DateTime(2035, 12, 31),
      helpText: isStart ? '选择最早出发日期' : '选择最晚返程日期',
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: initial.hour, minute: initial.minute),
      helpText: isStart ? '选择最早出发时间' : '选择最晚返程时间',
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child!,
      ),
    );
    if (time == null || !mounted) return;
    final instant = RoomTime.fromWallTime(
      DateTime.utc(date.year, date.month, date.day, time.hour, time.minute),
    );
    setState(() {
      _draftTouched = true;
      if (isStart) {
        _startAt = instant;
      } else {
        _endAt = instant;
      }
    });
  }

  Future<void> _createRoom() async {
    final displayName = _displayNameController.text.trim();
    final roomName = _roomNameController.text.trim();
    if (roomName.isEmpty || displayName.isEmpty) {
      _reportError(StateError('请填写房间名称和你的显示名。'));
      return;
    }
    await _performMembershipOperation(
      () => _repository.createRoom({
        'room_name': roomName,
        'display_name': displayName,
        'trip_date': _dateOnly(_tripDate),
        'timezone': 'Asia/Shanghai',
      }),
      initialRoomSettings: {
        'unlimited_members': _unlimitedMembers,
        'capacity_limit': _unlimitedMembers ? null : _customCapacityLimit,
      },
    );
  }

  Future<void> _joinRoom() async {
    final displayName = _displayNameController.text.trim();
    final inviteCode = _inviteController.text.trim();
    if (displayName.isEmpty || inviteCode.isEmpty) {
      _reportError(StateError('请填写显示名和邀请码。'));
      return;
    }
    await _performMembershipOperation(
      () => _repository.joinRoom({
        'invite_code': inviteCode,
        'display_name': displayName,
      }),
    );
  }

  Future<void> _performMembershipOperation(
    Future<RoomIdentity> Function() operation, {
    Map<String, dynamic>? initialRoomSettings,
  }) async {
    if (_store == null || _busy) return;
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final identity = await operation();
      if (!mounted) return;
      _resetEntryFields();
      _identity = identity;
      _pendingOperation = null;
      _tab = 0;
      _resetPreferenceDraft();
      if (initialRoomSettings != null) {
        await _OnlineRoomLocalExtras.saveRoomSettings(
          identity.roomId,
          initialRoomSettings,
        );
      }
      await _loadRoomExtras(identity.roomId);
      if (mounted) setState(() => _notice = '已连接房间，正在读取最新快照。');
      await _refresh(showSpinner: false);
    } on Object catch (error) {
      _pendingOperation = await _store!.loadPendingOperation();
      _reportError(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _retryPendingOperation() async {
    if (_store == null || _busy || _server.isEmpty) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      _identity = await _repository.retryPendingOperation();
      if (!mounted) return;
      _resetEntryFields();
      _pendingOperation = null;
      _resetPreferenceDraft();
      await _refresh(showSpinner: false);
    } on Object catch (error) {
      _pendingOperation = await _store!.loadPendingOperation();
      _reportError(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _refresh({bool showSpinner = true}) async {
    final identity = _identity;
    if (!mounted || _store == null || identity == null || _refreshing || _server.isEmpty) return;
    if (mounted) {
      setState(() {
        _refreshing = true;
        _error = null;
      });
    }
    try {
      final snapshot = await _repository.refresh(identity);
      if (!mounted) return;
      _validateViewer(snapshot, identity);
      final firstSnapshot = _snapshot == null;
      final prevRev = _lastSeenPreferenceRevision;
      final remoteEdited = !firstSnapshot &&
          prevRev != null &&
          snapshot.preferenceRevision > prevRev;
      _lastSeenPreferenceRevision = snapshot.preferenceRevision;
      setState(() {
        if (_snapshot?.lockedPlan?.version != snapshot.lockedPlan?.version ||
            _snapshot?.candidateBatch?.candidateBatchId !=
                snapshot.candidateBatch?.candidateBatchId) {
          _checkedInNodeIds.clear();
          _expandedCandidateIds.clear();
        }
        _snapshot = snapshot;
        if (snapshot.candidateBatch != null ||
            snapshot.selectedPlan != null ||
            snapshot.phase != 'collecting' ||
            snapshot.submittedCount == snapshot.requiredCount) {
          _clearLocalPlans();
        }
        _refreshing = false;
        _snapshotStale = false;
        _notice = '已同步 · ${RoomTime.format(DateTime.now().toUtc())}';
        if (firstSnapshot && !_draftTouched) {
          _tripDate = DateTime.parse(snapshot.tripDate);
          _resetPreferenceDraft();
        }
      });
      if (remoteEdited &&
          _autoGenerateCandidates &&
          snapshot.phase == 'collecting' &&
          snapshot.candidateBatch == null &&
          snapshot.submittedCount < snapshot.requiredCount) {
        _regenerateAutoCandidates(
          reason: '检测到成员修改了计划（修订 v${snapshot.preferenceRevision}），已更新本机预演',
        );
      }
    } on Object catch (error) {
      if (!mounted) return;
      setState(() {
        _refreshing = false;
        _snapshotStale = _snapshot != null;
        _error = _friendlyError(error);
      });
    }
  }

  void _validateViewer(RoomSnapshot room, RoomIdentity member) {
    if (room.roomId != member.roomId ||
        room.viewerMemberId != member.memberId) {
      throw const FormatException('房间或成员不符，请刷新核对。');
    }
  }

  void _clearLocalPlans() {
    _autoCandidates = const [];
    _autoGenBanner = null;
    _localVotes.clear();
    _localSelectedPlan = null;
    _localConfirmedIds.clear();
    _pendingEmergency = null;
  }

  // Only read after an ambiguous write. Replaying a mutation could apply it twice.
  Future<void> _recoverWrite(Object error) async {
    if (!mounted) return;
    final conflict = error is RoomApiException && error.statusCode == 409;
    final uncertain = error is! RoomApiException ||
        error.statusCode == 0 ||
        error.statusCode >= 500 ||
        error.code == 'INVALID_RESPONSE';
    if (!conflict && !uncertain) {
      _reportError(error);
      return;
    }
    setState(() => _snapshotStale = true);
    await _refresh(showSpinner: false);
    if (!mounted) return;
    final result = _snapshotStale ? '刷新失败，请恢复网络后刷新。' : '已刷新，请核对最新状态。';
    final message =
        conflict ? '${_friendlyError(error)} $result' : '未收到完整响应，未重复提交。$result';
    setState(() => _notice = message);
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _runTripTask(_TripTask task, {bool refresh = false}) async {
    final member = _identity;
    final room = _snapshot;
    if (member == null || room == null || _blocked) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await task((operation, payload) async {
        if (!mounted || _identity != member || room != _snapshot) {
          throw StateError('房间已更新。');
        }
        final result =
            await _repository.api.postRoom(member, operation, payload);
        if (!mounted ||
            _identity != member ||
            room != _snapshot ||
            (result['room_id'] != null && result['room_id'] != room.roomId)) {
          throw const FormatException('响应与当前房间不匹配。');
        }
        return result;
      });
      if (refresh && mounted) await _refresh(showSpinner: false);
    } on Object catch (error) {
      if (refresh || (error is RoomApiException && error.statusCode == 409)) {
        await _recoverWrite(error);
      } else {
        _reportError(error);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _rehearse() async {
    final room = _snapshot;
    if (_blocked ||
        room == null ||
        room.phase != 'collecting' ||
        room.tripDate != '2026-12-05') {
      return;
    }
    try {
      final file =
          jsonDecode(await rootBundle.loadString('assets/rehearsal.json'))
              as JsonMap;
      final person = file[room.viewerMemberId] as JsonMap?;
      if (!mounted || person == null || room != _snapshot) return;
      final accepted = await _ask(
          context,
          '填入降雨演练样例？',
          '仅替换本机表单，核对后需手动提交。\n\n13:30–17:00 · 地铁、公交、步行\n含往返上限 ${_candidateMoney(person["budget_cap"])}，无禁忌。\n兴趣：${_displayTags((person["interest_tags"] as List).cast<String>())}',
          '填入样例');
      if (!accepted || !mounted || room != _snapshot || _blocked) return;
      setState(() {
        _resetPreferenceDraft();
        _restorePreferenceDraft(person);
        _error = null;
        _notice = '已填入本机演练样例，请核对后提交。';
      });
    } on Object catch (e) {
      _reportError(e);
    }
  }

  Future<void> _extractDraft() async {
    final room = _snapshot;
    final member = _identity;
    if (_blocked ||
        room == null ||
        member == null ||
        room.phase != 'collecting') {
      return;
    }
    final result = await showDialog<Object>(
        context: context,
        builder: (_) => _DraftDialog(
              text: _draftText,
              extract: (text) async => PreferenceDraft.fromResponse(
                  await _repository.api
                      .postRoom(member, RoomOperation.extract, {'text': text}),
                  room),
            ));
    if (!mounted || room != _snapshot || member != _identity) return;
    if (result is RoomApiException) {
      await _recoverWrite(result);
      return;
    }
    if (result is! PreferenceDraft) return;
    final data = result.values;
    final windows = (data['available_windows'] as List? ?? []).cast<JsonMap>();
    final window =
        windows.isEmpty ? null : RoomTimeWindow.fromJson(windows.first);
    final taboo = (data['taboo_tags'] as List?)?.cast<String>();
    setState(() {
      _startAt = window?.start;
      _endAt = window?.end;
      _budgetController.text =
          data['budget_cap'] == null ? '' : _formatCents(data['budget_cap']);
      _selectedTransport
        ..clear()
        ..addAll(TransportCodes.normalizeAll(
            (data['allowed_transport'] as List? ?? []).cast<String>()));
      _noTaboosConfirmed = taboo != null && taboo.isEmpty;
      _tabooController.text = _displayTags(taboo ?? []);
      _interestController.text =
          _displayTags((data['interest_tags'] as List? ?? []).cast<String>());
      _mustVisit.text =
          _displayTags((data['must_visit_tags'] as List? ?? []).cast<String>());
      _restoredPreferencePayload = data;
      _questions = result._prompts;
      _draftTouched = true;
      _notice = '已填入草稿，核对后请手动提交。';
      _error = null;
    });
  }

  Future<void> _savePreferences() async {
    final identity = _identity;
    if (identity == null || _store == null || _busy || _refreshing) return;
    if (_blocked || _snapshot?.phase != 'collecting') return;
    final budgetCents = parseYuanToCents(_budgetController.text);
    final start = _startAt;
    final end = _endAt;
    if (start == null || end == null || !end.isAfter(start)) {
      _reportError(StateError('请设置有效时间，结束时间必须晚于开始时间。'));
      return;
    }
    if (budgetCents == null) {
      _reportError(StateError('预算请输入非负金额，最多保留两位小数。'));
      return;
    }
    if (_selectedTransport.isEmpty) {
      _reportError(StateError('请至少选择一种可接受的交通方式。'));
      return;
    }
    final tabooTags = _parseTags(_tabooController.text);
    if (!_noTaboosConfirmed && tabooTags.isEmpty) {
      _reportError(StateError('请明确勾选“没有地点禁忌”，或填写不想去的地点。'));
      return;
    }
    final interestTags = _parseTags(_interestController.text);
    final must = _parseTags(_mustVisit.text);
    if (must.any(tabooTags.contains)) {
      _reportError(StateError('必去地点不能与禁忌重复。'));
      return;
    }
    final payload = <String, dynamic>{
      'available_windows': [
        {'start': RoomTime.toIso8601(start), 'end': RoomTime.toIso8601(end)},
      ],
      'budget_cap': budgetCents,
      'budget_basis': {
        'includes_transport': true,
        'scope': 'per_person',
        'share_rule': null,
      },
      'allowed_transport': TransportCodes.normalizeAll(_selectedTransport),
      'taboo_tags': _noTaboosConfirmed ? <String>[] : tabooTags,
      'must_visit_tags': must,
      'interest_tags': interestTags,
      'interest_weight': {
        for (final e
            in (_restoredPreferencePayload['interest_weight'] as Map? ?? {})
                .entries)
          if (interestTags.contains(e.key)) e.key.toString(): e.value,
      },
      'walk_tolerance': _restoredPreferencePayload['walk_tolerance'] ?? 0,
      'declared_level': {
        'must_return_by': 'must',
        'budget_cap': 'must',
        'transport': 'must',
        'walk': 'prefer',
        ...?_restoredPreferencePayload['declared_level'] as JsonMap?,
        'must_visit': must.isEmpty ? 'none' : 'must',
      },
    };
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final seqBefore = _autoGenSequence;
      await _repository.savePreferences(identity, payload);
      if (!mounted) return;
      setState(() {
        _notice = '偏好已保存，正在刷新房间。';
        _draftText.clear();
        _questions = [];
      });
      await _refresh(showSpinner: false);
      if (!mounted) return;
      if (_autoGenerateCandidates &&
          _autoGenSequence == seqBefore &&
          !_snapshotStale &&
          _snapshot?.phase == 'collecting' &&
          _snapshot?.candidateBatch == null &&
          _snapshot!.submittedCount < _snapshot!.requiredCount) {
        _regenerateAutoCandidates(
          reason: '你已修改计划，已更新本机预演方案（第 ${_autoGenSequence + 1} 次）',
        );
      }
    } on Object catch (error) {
      await _recoverWrite(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _regenerateAutoCandidates({required String reason}) {
    final snap = _snapshot;
    final identity = _identity;
    if (snap == null ||
        snap.candidateBatch != null ||
        snap.phase != 'collecting') {
      return;
    }
    final nextSeq = _autoGenSequence + 1;
    final memberIds = (snap.members.isNotEmpty)
        ? snap.members.map((m) => m.memberId).toList()
        : <String>[identity?.memberId ?? 'm01'];
    final generated = OnlineCandidateAutoEngine.generateCandidates(
      tripDate: snap.tripDate,
      memberIds: memberIds,
      commonStart: snap.summary?.commonWindows.isNotEmpty == true
          ? snap.summary!.commonWindows.first.start
          : null,
      commonEnd: snap.summary?.commonWindows.isNotEmpty == true
          ? snap.summary!.commonWindows.first.end
          : null,
      commonTransports: snap.summary?.commonTransports,
      minBudgetCents: snap.summary?.minimumBudgetCents,
      myInterests: _parseTags(_interestController.text),
      myTaboos: _parseTags(_tabooController.text),
      myStartAt: _startAt,
      myEndAt: _endAt,
      myTransports: _selectedTransport.toList(),
      myBudgetCents: parseYuanToCents(_budgetController.text),
      revision: nextSeq,
    );
    if (!mounted) return;
    setState(() {
      _autoGenSequence = nextSeq;
      _autoCandidates = generated;
      _autoGenBanner = reason;
      _localVotes.clear();
      _localSelectedPlan = null;
      _localConfirmedIds.clear();
      _notice = reason;
      _checkedInNodeIds.clear();
    });
  }

  Future<void> _publishCandidates() async {
    final identity = _identity;
    final snapshot = _snapshot;
    if (identity == null || snapshot == null || _busy || _refreshing) return;
    if (identity.role != 'organizer') {
      _reportError(StateError('只有房间发起人可以生成候选方案。'));
      return;
    }
    if (_blocked || snapshot.phase != 'collecting') return;
    if (snapshot.submittedCount != snapshot.requiredCount) {
      if (_unlimitedMembers) {
        _regenerateAutoCandidates(
          reason: '已更新本机参考方案，尚未发布到房间。',
        );
        return;
      }
      _reportError(StateError('请等所有成员提交偏好后再生成候选方案。'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final next = await _repository.api.publishCandidates(
        identity.roomId,
        identity.memberToken,
        collectionRound: snapshot.collectionRound,
        preferenceRevision: snapshot.preferenceRevision,
      );
      if (!mounted) return;
      _validateViewer(next, identity);
      setState(() {
        _snapshot = next;
        _snapshotStale = false;
        _clearLocalPlans();
        _notice = '候选方案已生成，成员可以查看并投票。';
      });
    } on Object catch (error) {
      await _recoverWrite(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _voteCandidate(String candidateId) async {
    final identity = _identity;
    final snapshot = _snapshot;
    if (identity == null || snapshot == null || _busy || _refreshing) {
      return;
    }
    if (_blocked || snapshot.execution != null) return;
    final batchId = snapshot.candidateBatch?.candidateBatchId;
    final usingServer = batchId != null &&
        _autoCandidates.isEmpty &&
        snapshot.candidates.any(
          (c) => c['candidate_id']?.toString() == candidateId,
        );
    if (!usingServer) {
      setState(() {
        _localVotes[identity.memberId] = candidateId;
        _error = null;
        _notice = '已投票给「${_candidateName(snapshot, candidateId)}」。';
      });
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final next = await _repository.api.voteCandidate(
        identity.roomId,
        identity.memberToken,
        candidateBatchId: batchId,
        candidateId: candidateId,
      );
      if (!mounted) return;
      _validateViewer(next, identity);
      setState(() {
        _snapshot = next;
        _snapshotStale = false;
        _notice = '已投票给「${_candidateName(next, candidateId)}」。';
      });
    } on Object catch (error) {
      await _recoverWrite(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _selectCandidate(String candidateId) async {
    final identity = _identity;
    final snapshot = _snapshot;
    if (identity == null || snapshot == null || _busy || _refreshing) {
      return;
    }
    if (identity.role != 'organizer') {
      _reportError(StateError('只有房间发起人可以选定最终方案。'));
      return;
    }
    if (_blocked || snapshot.execution != null) return;
    final batchId = snapshot.candidateBatch?.candidateBatchId;
    final usingServer = batchId != null &&
        _autoCandidates.isEmpty &&
        snapshot.candidates.any(
          (c) => c['candidate_id']?.toString() == candidateId,
        );
    if (!usingServer) {
      setState(() {
        _localSelectedPlan = PlanReferenceInfo(
          candidateId: candidateId,
          version: 'v1.0-auto-${_autoGenSequence == 0 ? 1 : _autoGenSequence}',
        );
        _localConfirmedIds
          ..clear()
          ..add(identity.memberId);
        _error = null;
        _notice =
            '已选定「${_candidateName(snapshot, candidateId)}」，可前往变更页查看天气/延误应急备选。';
      });
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      await _repository.api.selectCandidate(
        identity.roomId,
        identity.memberToken,
        candidateBatchId: batchId,
        candidateId: candidateId,
        expectedPlanVersion: snapshot.selectedPlan?.version,
      );
      if (!mounted) return;
      setState(() => _notice = '已选定方案，等待全员确认版本。');
      await _refresh(showSpinner: false);
    } on Object catch (error) {
      await _recoverWrite(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _confirmPlan() async {
    final identity = _identity;
    final selected = _snapshot?.selectedPlan;
    if (identity == null || _busy || _refreshing) return;
    if (_blocked || _snapshot?.execution != null) return;
    if (selected == null && _localSelectedPlan != null) {
      setState(() {
        _localConfirmedIds.add(identity.memberId);
        _notice = '已确认版本 ${_localSelectedPlan!.version}。';
      });
      return;
    }
    if (selected == null) return;
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      await _repository.api.confirmPlan(
        identity.roomId,
        identity.memberToken,
        candidateId: selected.candidateId,
        version: selected.version,
      );
      if (!mounted) return;
      setState(() => _notice = '已确认版本 ${selected.version}。');
      await _refresh(showSpinner: false);
    } on Object catch (error) {
      await _recoverWrite(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _reopenRoom() async {
    final identity = _identity;
    if (_blocked || _snapshot?.execution != null) return;
    final batchId = _snapshot?.candidateBatch?.candidateBatchId;
    if (identity == null || batchId == null || _busy || _refreshing) return;
    if (identity.role != 'organizer') {
      _reportError(StateError('只有房间发起人可以退回重新收集偏好。'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final next = await _repository.api.reopenRoom(
        identity.roomId,
        identity.memberToken,
        candidateBatchId: batchId,
      );
      if (!mounted) return;
      _validateViewer(next, identity);
      setState(() {
        _snapshot = next;
        _snapshotStale = false;
        _checkedInNodeIds.clear();
        _expandedCandidateIds.clear();
        _clearLocalPlans();
        _notice = '已重新开放偏好修改，成员可调整后重新生成候选。';
      });
    } on Object catch (error) {
      await _recoverWrite(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _addNegotiationMessage(String text) async {
    final identity = _identity;
    final trimmed = text.trim();
    if (identity == null || trimmed.isEmpty) return;
    final msg = NegotiationMessage(
      id: 'online-msg-${DateTime.now().microsecondsSinceEpoch}',
      memberId: identity.memberId,
      authorName: identity.displayName,
      role: identity.role,
      topic: _messageTopic,
      content: trimmed,
      createdAt: DateTime.now().toUtc(),
    );
    setState(() {
      _messages = [..._messages, msg];
      _messageController.clear();
    });
    await _OnlineRoomLocalExtras.saveMessages(identity.roomId, _messages);
  }

  void _resetEntryFields() {
    _displayNameController.clear();
    _inviteController.clear();
    _roomNameController.text = _defaultRoomName;
    _joiningMode = false;
  }

  Future<void> _forgetIdentity() async {
    final accepted = await showDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            scrollable: true,
            title: const Text('清除本机房间身份？'),
            content: const Text('将清除本机的当前身份、填写内容、这间房的本地留言、应急记录和设置。保留服务地址与其他房间的数据。服务器仍保留成员，不会释放名额。'),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('取消'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('清除本机凭证'),
              ),
            ],
          ),
        ) ??
        false;
    if (!accepted || _store == null || !mounted || _busy || _refreshing) return;
    _toggleAutoSync(false);
    setState(() => _busy = true);
    try {
      await _store!.clearPendingOperation();
      await _store!.clearIdentity();
    } on Object {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = '本机信息未完全清除，请重试后再交给他人。';
        });
      }
      return;
    }
    if (!mounted) return;
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = false;
      _resetEntryFields();
      _tripDate = RoomTime.toWallTime(DateTime.now());
      _messageController.clear();
      _messageTopic = '时间协商';
      _checklistController.clear();
      _checklist
        ..clear()
        ..addAll(_defaultChecklist);
      _candidateFilter = _OnlineCandidateFilter.all;
      _candidateSort = _OnlineCandidateSort.original;
      _autoGenerateCandidates = true;
      _selectedScenario = EmergencyScenario.rain;
      _contingencyBaseCandidateId = null;
      _contingencyBumpCount = 0;
      _identity = null;
      _snapshot = null;
      _pendingOperation = null;
      _snapshotStale = false;
      _error = null;
      _tab = 0;
      _messages = [];
      _checkedInNodeIds.clear();
      _expandedCandidateIds.clear();
      _pendingEmergency = null;
      _overrideNodes = [];
      _overrideCosts = {};
      _emergencyAuditLog.clear();
      _unlimitedMembers = true;
      _customCapacityLimit = null;
      _lastSeenPreferenceRevision = null;
      _autoCandidates = const [];
      _autoGenSequence = 0;
      _autoGenBanner = null;
      _localVotes.clear();
      _localSelectedPlan = null;
      _localConfirmedIds.clear();
      _notice = '本机凭证已清除。服务器中的成员记录仍保留。';
      _resetPreferenceDraft();
    });
  }

  String _friendlyError(Object error) {
    if (error is RoomApiException) return error.displayMessage;
    if (error is FormatException) return error.message;
    if (error is StateError) return error.message;
    if (error is PlatformException) return error.message ?? '日历保存失败。';
    return '操作未完成，请检查填写内容和服务状态后重试。';
  }

  void _reportError(Object error) {
    if (!mounted) return;
    final message = _friendlyError(error);
    setState(() => _error = message);
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text('操作未完成：$message')));
  }

  void _toggleControllerTag(TextEditingController controller, String label) {
    final current = controller.text
        .split(RegExp(r'[,，、]'))
        .map((e) => e.trim())
        .where((e) => e.isNotEmpty)
        .toList();
    if (current.contains(label)) {
      current.remove(label);
    } else {
      current.add(label);
    }
    setState(() {
      _draftTouched = true;
      controller.text = current.join('、');
    });
  }

  List<Map<String, dynamic>> _effectiveCandidates(RoomSnapshot? snapshot) {
    if (snapshot?.candidateBatch != null) return snapshot!.candidates;
    if (_autoCandidates.isNotEmpty) return _autoCandidates;
    return snapshot?.candidates ?? const [];
  }

  String _candidateName(RoomSnapshot? snapshot, String candidateId) {
    final candidates = _effectiveCandidates(snapshot);
    final found = candidates.where(
      (c) => c['candidate_id']?.toString() == candidateId,
    );
    if (found.isEmpty) return candidateId;
    return found.first['display_name']?.toString() ?? candidateId;
  }

  bool get _hasOnlineConflict {
    final snap = _snapshot;
    if (snap == null) return false;
    if (snap.summary != null &&
        (snap.summary!.commonWindows.isEmpty ||
            snap.summary!.commonTransports.isEmpty)) {
      return true;
    }
    final candidates = _effectiveCandidates(snap);
    if (candidates.any((c) => _needsAttention(c['rule_result']))) {
      return true;
    }
    if (snap.candidateBatch != null &&
        snap.candidates.isNotEmpty &&
        snap.candidateBatch!.feasibleCount == 0) {
      return true;
    }
    return false;
  }

  @override
  Widget build(BuildContext context) {
    final snap = _snapshot;
    final hasInRoom = _identity != null;

    return Scaffold(
      backgroundColor: AppColors.paper,
      appBar: AppBar(
        title: const Text('同行房间'),
        actions: [
          if (!hasInRoom && _pendingOperation == null)
            IconButton(
                tooltip: '房间服务设置',
                onPressed: _initializing || _busy ? null : _chooseServer,
                icon: const Icon(Icons.settings_outlined)),
          if (hasInRoom)
            IconButton(
              tooltip: '刷新房间快照',
              onPressed: _busy || _refreshing ? null : () => _refresh(),
              icon: _refreshing
                  ? const SizedBox.square(
                      dimension: 19,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: AppColors.brand,
                      ),
                    )
                  : const Icon(Icons.refresh_rounded),
            ),
        ],
      ),
      bottomNavigationBar: !hasInRoom
          ? null
          : Container(
              decoration: const BoxDecoration(
                border: Border(top: BorderSide(color: AppColors.line)),
              ),
              child: NavigationBar(
                selectedIndex: _tab,
                onDestinationSelected: (i) => setState(() => _tab = i),
                height: 66,
                destinations: [
                  const NavigationDestination(
                    icon: Icon(Icons.meeting_room_outlined),
                    selectedIcon: Icon(Icons.meeting_room),
                    label: '房间',
                  ),
                  NavigationDestination(
                    icon: Badge(
                      isLabelVisible: _effectiveCandidates(snap).isNotEmpty,
                      label: Text('${_effectiveCandidates(snap).length}'),
                      backgroundColor: AppColors.brand,
                      child: const Icon(Icons.map_outlined),
                    ),
                    selectedIcon: const Icon(Icons.map),
                    label: '候选',
                  ),
                  NavigationDestination(
                    icon: Badge(
                      isLabelVisible: snap?.lockedPlan != null ||
                          snap?.selectedPlan != null ||
                          _localSelectedPlan != null,
                      backgroundColor: AppColors.amber,
                      child: const Icon(Icons.cloud_outlined),
                    ),
                    selectedIcon: const Icon(Icons.cloud),
                    label: '变更',
                  ),
                  NavigationDestination(
                    icon: Badge(
                      isLabelVisible:
                          _hasOnlineConflict || _messages.isNotEmpty,
                      label: _messages.isNotEmpty
                          ? Text('${_messages.length}')
                          : null,
                      backgroundColor: _hasOnlineConflict
                          ? AppColors.coral
                          : AppColors.brand,
                      child: const Icon(Icons.forum_outlined),
                    ),
                    selectedIcon: const Icon(Icons.forum),
                    label: '协商',
                  ),
                ],
              ),
            ),
      body: _initializing
          ? const Center(
              child: CircularProgressIndicator(color: AppColors.brand),
            )
          : SafeArea(
              top: false,
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 720),
                  child: !hasInRoom
                      ? SingleChildScrollView(
                          padding: const EdgeInsets.fromLTRB(18, 12, 18, 28),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              if (_error != null) ...[
                                _MessageCard(_error!, isError: true),
                                const SizedBox(height: 10),
                              ],
                              if (_notice != null && _error == null) ...[
                                _MessageCard(_notice!),
                                const SizedBox(height: 10),
                              ],
                              _onlineWelcomeBanner(),
                              if (_server.isEmpty && _pendingOperation == null) ...[
                                const SizedBox(height: 12),
                                const Text('第七周测试版 · 首次使用请先设置本场服务。', style: _factLabel),
                                const SizedBox(height: 6),
                                OutlinedButton.icon(
                                  icon: const Icon(Icons.settings_outlined),
                                  label: const Text('设置本场服务'),
                                  onPressed: _busy ? null : _chooseServer,
                                ),
                              ] else if (_server.isNotEmpty)
                                Text('当前服务  $_server', style: _factLabel),
                              const SizedBox(height: 12),
                              if (_pendingOperation != null) _pendingCard(),
                              _membershipCard(),
                            ],
                          ),
                        )
                      : IndexedStack(
                          index: _tab,
                          children: [
                            _buildRoomTab(),
                            _buildCandidatesTab(),
                            _buildChangesTab(),
                            _buildNegotiationTab(),
                          ],
                        ),
                ),
              ),
            ),
    );
  }

  Widget _buildRoomTab() {
    return RefreshIndicator(
      onRefresh: () async {
        if (!_busy) await _refresh(showSpinner: false);
      },
      color: AppColors.brand,
      child: SingleChildScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(18, 8, 18, 28),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_error != null) ...[
              const SizedBox(height: 8),
              _MessageCard(_error!, isError: true),
            ],
            if (_notice != null && _error == null) ...[
              const SizedBox(height: 8),
              _MessageCard(_notice!),
            ],
            const SizedBox(height: 12),
            _roomCard(),
            const SizedBox(height: 14),
            if (_snapshot?.phase == 'collecting') _preferenceCard(),
            if (_snapshot?.lockedPlan != null)
              FilledButton.icon(
                  onPressed: () => setState(() => _tab = 2),
                  icon: const Icon(Icons.route),
                  label: const Text('查看行程与导出')),
          ],
        ),
      ),
    );
  }

  String _emptyCandidateNotice(RoomSnapshot? snap, RoomIdentity identity) {
    if (snap == null) return '请先在房间页刷新最新快照。';
    final batch = snap.candidateBatch;
    if (batch != null) {
      return batch.summaryMessage ?? '本批没有可用路线，请发起人退回收集并核对偏好和日期。';
    }
    final progress = '${snap.submittedCount}/${snap.requiredCount} 位成员已提交偏好';
    if (snap.submittedCount == snap.requiredCount) {
      return identity.role == 'organizer'
          ? '$progress。生成候选方案后，全组可见并可投票。'
          : '$progress。等待发起人生成共享候选方案。';
    }
    if (_unlimitedMembers && identity.role == 'organizer') {
      return '$progress。目前只能生成本机预演，全员提交后才能发布共享候选。';
    }
    return '$progress。全员提交后由发起人生成共享候选。';
  }

  Widget _buildCandidatesTab() {
    final snap = _snapshot;
    final identity = _identity!;
    final candidates = _effectiveCandidates(snap);
    if (snap?.execution != null) {
      return ListView(padding: const EdgeInsets.all(18), children: [
        const _MessageCard('行程已经开始，投票和选定已关闭。请以变更页的当前行程为准。'),
        FilledButton(
            onPressed: () => setState(() => _tab = 2),
            child: const Text('查看当前行程')),
      ]);
    }
    if (snap == null || candidates.isEmpty) {
      return SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(18, 18, 18, 28),
        child: AppCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                '暂无房间候选方案',
                style: TextStyle(
                  color: AppColors.ink,
                  fontSize: 16,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                _emptyCandidateNotice(snap, identity),
                style: const TextStyle(color: AppColors.muted, fontSize: 12.5),
              ),
              const SizedBox(height: 14),
              if (snap?.candidateBatch != null && identity.role == 'organizer')
                OutlinedButton.icon(
                  onPressed: _blocked ? null : _reopenRoom,
                  icon: const Icon(Icons.edit_outlined),
                  label: const Text('退回重新收集偏好'),
                )
              else if (snap != null &&
                  snap.phase == 'collecting' &&
                  identity.role == 'organizer' &&
                  (snap.submittedCount == snap.requiredCount ||
                      _unlimitedMembers))
                FilledButton.icon(
                  onPressed: _blocked ? null : _publishCandidates,
                  icon: const Icon(Icons.auto_awesome_outlined),
                  label: Text(snap.submittedCount == snap.requiredCount
                      ? '生成候选方案'
                      : '生成本机预演'),
                )
              else
                OutlinedButton.icon(
                  onPressed: () => setState(() => _tab = 0),
                  icon: const Icon(Icons.arrow_back_rounded, size: 17),
                  label: const Text('返回房间页'),
                ),
            ],
          ),
        ),
      );
    }

    final batch = snap.candidateBatch;
    final usingServerBatch =
        batch != null && _autoCandidates.isEmpty && snap.candidates.isNotEmpty;
    final voting = snap.voting;
    final counts = usingServerBatch
        ? (voting?.counts ?? const <String, int>{})
        : <String, int>{
            for (final cid in _localVotes.values.toSet())
              cid: _localVotes.values.where((v) => v == cid).length,
          };
    final tally = PlanScoring.tallyVotes(counts);
    final myInterests = _parseTags(_interestController.text);
    final myBudgetCents = parseYuanToCents(_budgetController.text);
    final commonTransports =
        snap.summary?.commonTransports.toSet() ?? const <String>{};

    CandidateScore scoreFor(Map<String, dynamic> c) =>
        PlanScoring.scoreOnlineCandidate(
          candidate: c,
          viewerMemberId: usingServerBatch ? snap.viewerMemberId : null,
          myInterests: myInterests,
          myBudgetCents: myBudgetCents,
          commonTransports: commonTransports,
          memberCount: snap.members.length,
        );

    var visible = candidates.where((c) {
      final result = c['rule_result'];
      final status = result is Map ? result['status']?.toString() : null;
      if (_candidateFilter == _OnlineCandidateFilter.feasible) {
        return status == 'feasible';
      }
      if (_candidateFilter == _OnlineCandidateFilter.indoor) {
        final nodes = (c['nodes'] as List? ?? const []).whereType<Map>();
        final acts = nodes.where((n) => n['kind'] == 'activity').toList();
        return acts.isNotEmpty && acts.every((n) => n['indoor'] == true);
      }
      return true;
    }).toList();

    if (_candidateSort == _OnlineCandidateSort.scoreDesc) {
      visible.sort(
        (a, b) => scoreFor(b).totalScore.compareTo(scoreFor(a).totalScore),
      );
    } else if (_candidateSort == _OnlineCandidateSort.votesDesc) {
      visible.sort((a, b) {
        final va = counts[a['candidate_id']?.toString() ?? ''] ?? 0;
        final vb = counts[b['candidate_id']?.toString() ?? ''] ?? 0;
        if (vb != va) return vb.compareTo(va);
        return scoreFor(b).totalScore.compareTo(scoreFor(a).totalScore);
      });
    } else if (_candidateSort == _OnlineCandidateSort.costAsc) {
      int avgCost(Map<String, dynamic> c) {
        final m = c['cost_per_member'];
        if (m is! Map || m.isEmpty) return 1 << 29;
        final vals = m.values.whereType<int>().toList();
        if (vals.isEmpty) return 1 << 29;
        return vals.reduce((x, y) => x + y) ~/ vals.length;
      }

      visible.sort((a, b) => avgCost(a).compareTo(avgCost(b)));
    }

    final selectedPlan = usingServerBatch
        ? snap.selectedPlan
        : (_localSelectedPlan ?? snap.selectedPlan);
    final lockedPlan = usingServerBatch ? snap.lockedPlan : null;
    final confirmedIds = usingServerBatch
        ? (snap.confirmationProgress?.confirmedMemberIds ?? const <String>[])
        : _localConfirmedIds.toList();
    final isOrganizer = identity.role == 'organizer';
    final totalMembersForConfirm = usingServerBatch
        ? (snap.confirmationProgress?.requiredCount ?? snap.requiredCount)
        : snap.members.length;
    final votedCountDisplay =
        usingServerBatch ? (voting?.votedCount ?? 0) : _localVotes.length;
    final requiredVoteDisplay = usingServerBatch
        ? (voting?.requiredCount ?? snap.requiredCount)
        : snap.members.length;

    return RefreshIndicator(
      onRefresh: () async {
        if (!_busy) await _refresh(showSpinner: false);
      },
      color: AppColors.brand,
      child: SingleChildScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(18, 12, 18, 28),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_error != null) ...[
              _MessageCard(_error!, isError: true),
              const SizedBox(height: 10),
            ],
            if (_notice != null &&
                _error == null &&
                _notice != _autoGenBanner) ...[
              _MessageCard(_notice!),
              const SizedBox(height: 10),
            ],
            if (usingServerBatch) ...[
              if (lockedPlan != null)
                FilledButton.icon(
                    onPressed: () => setState(() => _tab = 2),
                    icon: const Icon(Icons.route),
                    label: const Text('前往行程与导出')),
              Text(
                  '共享候选 · ${batch.datasetVersion ?? "版本待补"} · ${batch.plannerVersion ?? "规划器"}',
                  style: _factLabel),
              if (batch.summaryMessage != null)
                Text(batch.summaryMessage!, style: _factLabel),
              const SizedBox(height: 10),
            ] else
              _MessageCard('本机预演 · ${snap.submittedCount}/${snap.requiredCount} 位成员已提交偏好。'
                  '投票和选定仅在这台设备生效。全员提交后由发起人生成共享候选。'),
            if (_autoGenBanner != null) ...[
              AppCard(
                backgroundColor: AppColors.warmSoft,
                borderColor: AppColors.sandLine,
                padding:
                    const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                child: Row(
                  children: [
                    const Icon(
                      Icons.auto_awesome,
                      color: AppColors.warmAccent,
                      size: 18,
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        _autoGenBanner!,
                        style: const TextStyle(
                          color: AppColors.ink,
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 10),
            ],
            AppCard(
              backgroundColor: AppColors.sky,
              borderColor: AppColors.skyLine,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      const Icon(
                        Icons.how_to_vote_outlined,
                        color: AppColors.brand,
                        size: 19,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          lockedPlan != null
                              ? '全员已锁定 ${lockedPlan.version} · ${_candidateName(snap, lockedPlan.candidateId)}'
                              : selectedPlan != null
                                  ? '已选定 ${_candidateName(snap, selectedPlan.candidateId)}（${selectedPlan.version}）· ${confirmedIds.length}/$totalMembersForConfirm 已确认'
                                  : tally.winnerId != null && !tally.isTie
                                      ? '当前最高票：${_candidateName(snap, tally.winnerId!)}（${tally.topVotes} 票）'
                                      : tally.isTie
                                          ? '当前平票（${tally.topVotes} 票），请投票或由房主定案'
                                          : usingServerBatch
                                              ? '请为可行的共享方案投票'
                                              : '本机预演，投票不会提交到房间',
                          style: const TextStyle(
                            color: AppColors.ink,
                            fontSize: 12.5,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      if (usingServerBatch ? voting != null : true)
                        AppPill(
                          label: '$votedCountDisplay/$requiredVoteDisplay 已投',
                          backgroundColor: Colors.white,
                          foregroundColor: AppColors.brand,
                        ),
                    ],
                  ),
                  if (isOrganizer &&
                      (!usingServerBatch ||
                          (snap.phase == 'candidates' &&
                              votedCountDisplay == requiredVoteDisplay)) &&
                      tally.winnerId != null &&
                      !tally.isTie) ...[
                    const SizedBox(height: 10),
                    FilledButton.icon(
                      onPressed: _blocked
                          ? null
                          : () => _selectCandidate(tally.winnerId!),
                      icon: const Icon(Icons.emoji_events_outlined, size: 17),
                      label: Text(
                        '按最高票定案：${_candidateName(snap, tally.winnerId!)}（${tally.topVotes} 票）',
                      ),
                    ),
                  ],
                  if (isOrganizer &&
                      usingServerBatch &&
                      snap.execution == null) ...[
                    const SizedBox(height: 8),
                    OutlinedButton.icon(
                      onPressed: _blocked ? null : _reopenRoom,
                      icon: const Icon(Icons.edit_outlined, size: 16),
                      label: const Text('退回重新收集偏好'),
                    ),
                  ],
                ],
              ),
            ),
            if (_hasOnlineConflict) ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: AppColors.coralSoft,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: AppColors.roseLine),
                ),
                child: Row(
                  children: [
                    const Icon(
                      Icons.warning_amber_rounded,
                      color: AppColors.coralDark,
                      size: 18,
                    ),
                    const SizedBox(width: 8),
                    const Expanded(
                      child: Text(
                        '有候选存在冲突或缺项，请在方案下方或协商页查看详情。',
                        style: TextStyle(
                          color: AppColors.coralDark,
                          fontSize: 12,
                        ),
                      ),
                    ),
                    TextButton(
                      onPressed: () => setState(() => _tab = 3),
                      child: const Text('去协商'),
                    ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: 12),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                _OnlineChip(
                  label: '全部 (${candidates.length})',
                  selected: _candidateFilter == _OnlineCandidateFilter.all,
                  onTap: () => setState(
                    () => _candidateFilter = _OnlineCandidateFilter.all,
                  ),
                ),
                _OnlineChip(
                  label: '仅可行',
                  selected: _candidateFilter == _OnlineCandidateFilter.feasible,
                  onTap: () => setState(
                    () => _candidateFilter = _OnlineCandidateFilter.feasible,
                  ),
                ),
                _OnlineChip(
                  label: '全室内',
                  selected: _candidateFilter == _OnlineCandidateFilter.indoor,
                  onTap: () => setState(
                    () => _candidateFilter = _OnlineCandidateFilter.indoor,
                  ),
                ),
                PopupMenuButton<_OnlineCandidateSort>(
                  initialValue: _candidateSort,
                  onSelected: (v) => setState(() => _candidateSort = v),
                  itemBuilder: (_) => [
                    const PopupMenuItem(
                      value: _OnlineCandidateSort.scoreDesc,
                      child: Text('我的匹配分优先'),
                    ),
                    const PopupMenuItem(
                      value: _OnlineCandidateSort.votesDesc,
                      child: Text('投票最多优先'),
                    ),
                    const PopupMenuItem(
                      value: _OnlineCandidateSort.costAsc,
                      child: Text('人均费用最低'),
                    ),
                    PopupMenuItem(
                      value: _OnlineCandidateSort.original,
                      child: Text(usingServerBatch ? '共享顺序' : '默认排序'),
                    ),
                  ],
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 5,
                    ),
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
                          switch (_candidateSort) {
                            _OnlineCandidateSort.scoreDesc => '我的匹配',
                            _OnlineCandidateSort.votesDesc => '票数优先',
                            _OnlineCandidateSort.costAsc => '费用最低',
                            _OnlineCandidateSort.original =>
                              usingServerBatch ? '共享顺序' : '默认排序',
                          },
                          style: const TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
                InkWell(
                  onTap: () =>
                      _showOnlineCompareSheet(context, snap, scoreFor, counts),
                  borderRadius: BorderRadius.circular(8),
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 5,
                    ),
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
            ),
            const SizedBox(height: 12),
            ...visible.map((candidate) {
              final id = candidate['candidate_id']?.toString() ?? '';
              final name = candidate['display_name']?.toString() ?? id;
              final result = candidate['rule_result'];
              final status =
                  result is Map ? result['status']?.toString() : null;
              final ruleMsg = _ruleNotice(result, snap.members);
              final feasible = status == 'feasible';
              final score = scoreFor(candidate);
              final coverageNote = switch (score.viewerInterestHit) {
                true => '个人兴趣已命中',
                false => '个人兴趣未命中',
                null => '下方费用按成员分摊',
              };
              final explanation = !usingServerBatch && feasible
                  ? '本机预演，未核验全组条件'
                  : score.summary;
              final voteCnt = counts[id] ?? 0;
              final isMyVote = usingServerBatch
                  ? voting?.myCandidateId == id
                  : _localVotes[identity.memberId] == id;
              final isSelected = selectedPlan?.candidateId == id;
              final isRecommended = usingServerBatch
                  ? voting?.recommendedCandidateId == id
                  : id == 'auto-c01';
              final expanded = _expandedCandidateIds.contains(id);
              final nodes = (candidate['nodes'] as List? ?? const [])
                  .whereType<Map>()
                  .toList();
              final costs = candidate['cost_per_member'];
              final window = candidate['window'];

              return Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: AppCard(
                  padding: EdgeInsets.zero,
                  borderColor: isSelected ? AppColors.brand : AppColors.line,
                  borderWidth: isSelected ? 2 : 1,
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(13),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Container(
                          height: 4,
                          color: isSelected
                              ? AppColors.brand
                              : feasible
                                  ? AppColors.success
                                  : AppColors.coral,
                        ),
                        Padding(
                          padding: const EdgeInsets.all(15),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          name,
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
                                            AppPill(
                                              label: feasible
                                                  ? '可行'
                                                  : (status == 'infeasible'
                                                      ? '有冲突'
                                                      : '待定'),
                                              backgroundColor: feasible
                                                  ? AppColors.successSoft
                                                  : AppColors.coralSoft,
                                              foregroundColor: feasible
                                                  ? AppColors.success
                                                  : AppColors.coralDark,
                                              fontSize: 10.5,
                                            ),
                                            if (isRecommended)
                                              const AppPill(
                                                label: '系统推荐',
                                                backgroundColor:
                                                    AppColors.sky,
                                                foregroundColor:
                                                    AppColors.brand,
                                                fontSize: 10,
                                              ),
                                            if (isSelected)
                                              AppPill(
                                                label:
                                                    '已选定 ${selectedPlan!.version}',
                                                backgroundColor:
                                                    AppColors.brand,
                                                foregroundColor: Colors.white,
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
                              const SizedBox(height: 8),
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
                                  '本机评分 · 冲突消减 ${score.conflictScore}/50 · 相似契合 ${score.similarityScore}/35 · 稳健 ${score.resilienceScore}/15  ($explanation)',
                                  style: const TextStyle(
                                    color: AppColors.muted,
                                    fontSize: 11,
                                  ),
                                ),
                              ),
                              if (usingServerBatch &&
                                  candidate['score']?['group_score'] is num)
                                Text(
                                    '服务端群体覆盖 ${((candidate['score']['group_score'] as num) * 100).toStringAsFixed(1)}% · $coverageNote',
                                    style: _factLabel),
                              if (window is Map &&
                                  window['start'] != null &&
                                  window['end'] != null) ...[
                                const SizedBox(height: 8),
                                Text(
                                  '时段：${RoomTime.format(RoomTime.parse(window['start'] as String))} – ${RoomTime.format(RoomTime.parse(window['end'] as String))}',
                                  style: const TextStyle(
                                    color: AppColors.inkSoft,
                                    fontSize: 12,
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                              ],
                              if (nodes.isNotEmpty ||
                                  candidate['route'] != null) ...[
                                const SizedBox(height: 6),
                                Row(
                                  children: [
                                    Expanded(
                                      child: Text(
                                        nodes
                                            .where(
                                                (n) => n['kind'] == 'activity')
                                            .map(
                                              (n) =>
                                                  n['display_name']
                                                      ?.toString() ??
                                                  _onlinePlaceName(
                                                    n['place_tag']
                                                            ?.toString() ??
                                                        '',
                                                  ),
                                            )
                                            .join(' · '),
                                        style: const TextStyle(
                                          color: AppColors.ink,
                                          fontSize: 12.5,
                                        ),
                                      ),
                                    ),
                                    InkWell(
                                      onTap: () => setState(() {
                                        if (!_expandedCandidateIds.add(id)) {
                                          _expandedCandidateIds.remove(id);
                                        }
                                      }),
                                      child: Text(
                                        expanded ? '收起节点' : '展开节点',
                                        style: const TextStyle(
                                          color: AppColors.brand,
                                          fontSize: 11,
                                          fontWeight: FontWeight.w700,
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                                if (expanded) ...[
                                  const SizedBox(height: 8),
                                  if (candidate['route'] != null &&
                                      usingServerBatch)
                                    _RouteTimeline(
                                        plan: candidate,
                                        run: _runTripTask,
                                        disabled: _blocked)
                                  else
                                    _buildOnlineNodesPreview(nodes),
                                ],
                              ],
                              if (costs is Map && costs.isNotEmpty) ...[
                                const SizedBox(height: 8),
                                Wrap(
                                  spacing: 6,
                                  runSpacing: 4,
                                  children: snap.members.map((m) {
                                    final c = costs[m.memberId];
                                    if (c is! int) {
                                      return const SizedBox.shrink();
                                    }
                                    return AppPill(
                                      label:
                                          '${m.displayName} ¥${_formatCents(c)}',
                                      backgroundColor: AppColors.paper,
                                      foregroundColor: AppColors.ink,
                                      fontSize: 10.5,
                                    );
                                  }).toList(),
                                ),
                              ],
                              if (!feasible && ruleMsg != null) ...[
                                const SizedBox(height: 8),
                                Text(
                                  ruleMsg,
                                  style: const TextStyle(
                                    color: AppColors.coralDark,
                                    fontSize: 12,
                                  ),
                                ),
                              ],
                              const SizedBox(height: 10),
                              Row(
                                children: [
                                  Text(
                                    '$voteCnt 票',
                                    style: const TextStyle(
                                      color: AppColors.ink,
                                      fontSize: 12.5,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                  const Spacer(),
                                  if ((usingServerBatch
                                          ? (voting?.status == 'open')
                                          : true) &&
                                      feasible)
                                    TextButton.icon(
                                      onPressed: _blocked
                                          ? null
                                          : () => _voteCandidate(id),
                                      icon: Icon(
                                        isMyVote
                                            ? Icons.how_to_vote
                                            : Icons.how_to_vote_outlined,
                                        size: 16,
                                      ),
                                      label: Text(isMyVote
                                          ? '已投票'
                                          : usingServerBatch &&
                                                  voting?.myCandidateId != null
                                              ? '改投'
                                              : '投一票'),
                                    ),
                                  if (isOrganizer &&
                                      feasible &&
                                      (!usingServerBatch ||
                                          (snap.execution == null &&
                                              !isSelected &&
                                              votedCountDisplay ==
                                                  requiredVoteDisplay)))
                                    FilledButton(
                                      onPressed: _blocked
                                          ? null
                                          : () => _selectCandidate(id),
                                      style: FilledButton.styleFrom(
                                        minimumSize: const Size(84, 36),
                                        padding: const EdgeInsets.symmetric(
                                          horizontal: 12,
                                        ),
                                      ),
                                      child: Text(
                                          selectedPlan == null ? '选定' : '改选'),
                                    ),
                                ],
                              ),
                              if (isSelected &&
                                  (usingServerBatch
                                      ? snap.phase == 'confirming'
                                      : true)) ...[
                                const Divider(height: 18),
                                ...snap.members.map((m) {
                                  final confirmed = confirmedIds.contains(
                                    m.memberId,
                                  );
                                  return Padding(
                                    padding: const EdgeInsets.only(bottom: 4),
                                    child: Row(
                                      children: [
                                        AppMemberAvatar(
                                          name: m.displayName,
                                          color: AppColors.avatarColor(
                                            m.memberId,
                                          ),
                                          size: 22,
                                        ),
                                        const SizedBox(width: 8),
                                        Text(
                                          m.displayName,
                                          style: const TextStyle(fontSize: 12),
                                        ),
                                        const Spacer(),
                                        Text(
                                          confirmed ? '已确认' : '待确认',
                                          style: TextStyle(
                                            color: confirmed
                                                ? AppColors.success
                                                : AppColors.muted,
                                            fontSize: 11,
                                            fontWeight: FontWeight.w600,
                                          ),
                                        ),
                                      ],
                                    ),
                                  );
                                }),
                                const SizedBox(height: 8),
                                if (!confirmedIds.contains(identity.memberId))
                                  FilledButton.icon(
                                    onPressed: _blocked ? null : _confirmPlan,
                                    icon: const Icon(Icons.check_rounded),
                                    label: Text('确认 ${selectedPlan!.version}'),
                                  )
                                else
                                  Text(
                                    lockedPlan == null
                                        ? '你已确认当前版本，等待其他成员完成确认。'
                                        : isOrganizer
                                            ? '全员已确认 ${lockedPlan.version}，请到「变更」页开始行程。'
                                            : '全员已确认 ${lockedPlan.version}，等待发起人开始行程。',
                                    style: const TextStyle(
                                      color: AppColors.success,
                                      fontSize: 12,
                                      fontWeight: FontWeight.w600,
                                    ),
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
          ],
        ),
      ),
    );
  }

  Widget _buildOnlineNodesPreview(List<Map> nodes) {
    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: AppColors.paper,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppColors.line),
      ),
      child: Column(
        children: nodes.map((n) {
          final isTransit = n['kind'] == 'transit';
          final start = n['start'] != null
              ? RoomTime.format(RoomTime.parse(n['start'] as String))
                  .split(' ')
                  .last
              : '';
          final end = n['end'] != null
              ? RoomTime.format(RoomTime.parse(n['end'] as String))
                  .split(' ')
                  .last
              : '';
          final label = isTransit
              ? '${transportDisplayName(TransportCodes.normalize(n['mode']?.toString() ?? n['transport']?.toString() ?? ''))}接驳'
              : (n['display_name']?.toString() ??
                  _onlinePlaceName(n['place_tag']?.toString() ?? ''));
          return Padding(
            padding: const EdgeInsets.symmetric(vertical: 2),
            child: Row(
              children: [
                Text(
                  '$start–$end',
                  style: const TextStyle(color: AppColors.muted, fontSize: 11),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    label,
                    style: const TextStyle(
                      color: AppColors.ink,
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
              ],
            ),
          );
        }).toList(),
      ),
    );
  }

  void _showOnlineCompareSheet(
    BuildContext context,
    RoomSnapshot snap,
    CandidateScore Function(Map<String, dynamic>) scoreFor,
    Map<String, int> counts,
  ) {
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
                    '房间候选方案对比',
                    style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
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
                  columns: const [
                    DataColumn(label: Text('方案')),
                    DataColumn(label: Text('匹配分')),
                    DataColumn(label: Text('状态')),
                    DataColumn(label: Text('票数')),
                  ],
                  rows: _effectiveCandidates(snap).map((c) {
                    final id = c['candidate_id']?.toString() ?? '';
                    final name = c['display_name']?.toString() ?? id;
                    final score = scoreFor(c);
                    final status =
                        (c['rule_result'] as Map?)?['status']?.toString();
                    return DataRow(
                      cells: [
                        DataCell(
                          Text(
                            name,
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                        ),
                        DataCell(Text('${score.totalScore}分')),
                        DataCell(
                          Text(
                            status == 'feasible' ? '可行' : '有冲突',
                            style: TextStyle(
                              color: status == 'feasible'
                                  ? AppColors.success
                                  : AppColors.coralDark,
                            ),
                          ),
                        ),
                        DataCell(Text('${counts[id] ?? 0}')),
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

  Widget _buildChangesTab() {
    final snap = _snapshot;
    final identity = _identity!;
    final planRef =
        snap?.lockedPlan ?? snap?.selectedPlan ?? _localSelectedPlan;

    // Resolve base nodes and costs from active_plan or selected candidate
    List<Map<String, dynamic>> baseNodes = const [];
    Map<String, int> baseCosts = const {};
    String planTitle = '尚未选定方案';

    if (snap != null) {
      if (snap.activePlan != null) {
        baseNodes = _timeline(snap.activePlan!);
        if (snap.activePlan!['cost_per_member'] is Map) {
          baseCosts = Map<String, int>.from(
            snap.activePlan!['cost_per_member'] as Map,
          );
        }
        planTitle = snap.activePlan!['display_name']?.toString() ?? '执行方案';
      } else if (planRef != null) {
        final match = _effectiveCandidates(snap).where(
          (c) => c['candidate_id']?.toString() == planRef.candidateId,
        );
        if (match.isNotEmpty) {
          final c = match.first;
          planTitle = c['display_name']?.toString() ?? planRef.candidateId;
          baseNodes = (c['nodes'] as List? ?? const [])
              .whereType<Map>()
              .map((e) => Map<String, dynamic>.from(e))
              .toList();
          if (c['cost_per_member'] is Map) {
            baseCosts = Map<String, int>.from(c['cost_per_member'] as Map);
          }
        }
      }
    }

    final shared = snap?.lockedPlan != null;
    final hasOverride = !shared &&
        planRef != null &&
        _contingencyBaseCandidateId == planRef.candidateId &&
        _overrideNodes.isNotEmpty;
    final activeNodes = !shared && _pendingEmergency != null
        ? _pendingEmergency!.option.updatedNodes
        : (hasOverride ? _overrideNodes : baseNodes);
    final activeCosts = !shared && _pendingEmergency != null
        ? _pendingEmergency!.option.updatedCosts
        : (hasOverride && _overrideCosts.isNotEmpty
            ? _overrideCosts
            : baseCosts);

    if (snap == null || planRef == null || (!shared && activeNodes.isEmpty)) {
      return SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(18, 18, 18, 28),
        child: AppCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                '行程执行与突发预案',
                style: TextStyle(
                  color: AppColors.ink,
                  fontSize: 16,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 6),
              const Text(
                '待候选方案选定并进入确认/执行阶段后，可在此查看节点时间轴、模拟降雨/闭馆/交通延误预案、AA 费用与随行清单。',
                style: TextStyle(color: AppColors.muted, fontSize: 12.5),
              ),
              const SizedBox(height: 14),
              OutlinedButton.icon(
                onPressed: () => setState(() => _tab = 1),
                icon: const Icon(Icons.map_outlined, size: 17),
                label: const Text('前往候选方案'),
              ),
            ],
          ),
        ),
      );
    }

    final memberIds = snap.members.map((m) => m.memberId).toList();
    final options = shared
        ? const <EmergencyOption>[]
        : ContingencyEngine.buildOptions(
            scenario: _selectedScenario,
            activeNodes: hasOverride ? _overrideNodes : baseNodes,
            activeCosts: hasOverride && _overrideCosts.isNotEmpty
                ? _overrideCosts
                : baseCosts,
            memberIds: memberIds,
          );
    final versionNum = int.tryParse(planRef.version.replaceFirst('v', '')) ?? 1;
    final effectiveVersion =
        shared ? planRef.version : 'v${versionNum + _contingencyBumpCount}';
    final totalCents = activeCosts.values.fold<int>(0, (a, b) => a + b);

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(18, 12, 18, 28),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (shared) ...[
            if (_error != null || _snapshotStale)
              _MessageCard(_error ?? '请刷新后操作。', isError: true),
            _JourneyPanel(
                snapshot: snap,
                run: _runTripTask,
                disabled: _blocked,
                busy: _busy),
          ] else
            AppCard(
              backgroundColor: AppColors.sky,
              borderColor: AppColors.skyLine,
              child: Row(
                children: [
                  const Icon(Icons.route_outlined, color: AppColors.brand),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '$planTitle · $effectiveVersion',
                          style: const TextStyle(
                            color: AppColors.ink,
                            fontSize: 14.5,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          snap.lockedPlan != null
                              ? '已全员锁定，支持节点打卡与应急替换'
                              : '等待成员确认中，可预演突发预案',
                          style: const TextStyle(
                            color: AppColors.inkSoft,
                            fontSize: 11.5,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          const SizedBox(height: 14),
          ExpansionTile(
            initiallyExpanded: !shared,
            maintainState: false,
            tilePadding: EdgeInsets.zero,
            title: Text(
                '行程打卡 · ${_checkedInNodeIds.length}/${activeNodes.length}'),
            children: [
              ...activeNodes.indexed.map((item) {
                final n = item.$2;
                final nid =
                    '${planRef.candidateId}/$effectiveVersion/${item.$1}';
                final checked = _checkedInNodeIds.contains(nid);
                final isTransit = n['kind'] == 'transit';
                final s = n['start'] != null
                    ? RoomTime.format(RoomTime.parse(n['start'] as String))
                        .split(' ')
                        .last
                    : '';
                final e = n['end'] != null
                    ? RoomTime.format(RoomTime.parse(n['end'] as String))
                        .split(' ')
                        .last
                    : '';
                final title = isTransit
                    ? '${transportDisplayName(TransportCodes.normalize(n['mode']?.toString() ?? n['transport']?.toString() ?? ''))}接驳'
                    : (n['display_name']?.toString() ??
                        _onlinePlaceName(n['place_tag']?.toString() ?? ''));
                return Container(
                  margin: const EdgeInsets.only(bottom: 7),
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: AppColors.line),
                  ),
                  child: Row(
                    children: [
                      InkWell(
                        onTap: () => setState(() {
                          if (!_checkedInNodeIds.add(nid)) {
                            _checkedInNodeIds.remove(nid);
                          }
                        }),
                        child: Icon(
                          checked
                              ? Icons.check_circle
                              : Icons.radio_button_unchecked,
                          size: 20,
                          color: checked ? AppColors.success : AppColors.muted,
                        ),
                      ),
                      const SizedBox(width: 10),
                      Text(
                        '$s–$e',
                        style: const TextStyle(
                          color: AppColors.muted,
                          fontSize: 11.5,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          title,
                          style: TextStyle(
                            color: AppColors.ink,
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                            decoration:
                                checked ? TextDecoration.lineThrough : null,
                          ),
                        ),
                      ),
                    ],
                  ),
                );
              }),
              const SizedBox(height: 14),
            ],
          ),
          if (!shared)
            AppCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text(
                    '突发情况应急预案 · 本机预演',
                    style: TextStyle(
                      color: AppColors.ink,
                      fontSize: 14,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    _selectedScenario.subtitle,
                    style:
                        const TextStyle(color: AppColors.muted, fontSize: 11.5),
                  ),
                  const SizedBox(height: 10),
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: EmergencyScenario.values
                        .map(
                          (s) => _OnlineChip(
                            label: s.title,
                            selected: _selectedScenario == s,
                            onTap: () => setState(() {
                              _selectedScenario = s;
                              _pendingEmergency = null;
                            }),
                          ),
                        )
                        .toList(),
                  ),
                  const SizedBox(height: 10),
                  ...options.map((opt) {
                    final previewing =
                        _pendingEmergency?.option.optionId == opt.optionId;
                    return Container(
                      margin: const EdgeInsets.only(bottom: 7),
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color:
                            previewing ? AppColors.sky : AppColors.paper,
                        borderRadius: BorderRadius.circular(9),
                        border: Border.all(
                          color: previewing ? AppColors.brand : AppColors.line,
                        ),
                      ),
                      child: Row(
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  '${opt.title} (${opt.costDeltaPerPersonYuan == 0 ? '费用不变' : opt.costDeltaPerPersonYuan > 0 ? '+¥${opt.costDeltaPerPersonYuan}/人' : '-¥${-opt.costDeltaPerPersonYuan}/人'})',
                                  style: const TextStyle(
                                    fontSize: 12.5,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                                const SizedBox(height: 2),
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
                          TextButton(
                            onPressed: () => setState(() {
                              _pendingEmergency = EmergencyPreview(
                                previewId:
                                    'online-emg-${DateTime.now().millisecondsSinceEpoch}',
                                baseVersion: effectiveVersion,
                                createdAt: DateTime.now().toUtc(),
                                option: opt,
                              );
                            }),
                            child: Text(previewing ? '预览中' : '预览'),
                          ),
                        ],
                      ),
                    );
                  }),
                  if (_pendingEmergency != null) ...[
                    const SizedBox(height: 6),
                    Row(
                      children: [
                        Expanded(
                          child: FilledButton.icon(
                            onPressed: () async {
                              final opt = _pendingEmergency!.option;
                              final nextBump = _contingencyBumpCount + 1;
                              final nextVer = 'v${versionNum + nextBump}';
                              final log =
                                  '${opt.scenario.title} → ${opt.title} ($effectiveVersion→$nextVer)';
                              setState(() {
                                _contingencyBaseCandidateId =
                                    planRef.candidateId;
                                _overrideNodes = opt.updatedNodes;
                                _overrideCosts = opt.updatedCosts;
                                _contingencyBumpCount = nextBump;
                                _emergencyAuditLog.add(log);
                                _pendingEmergency = null;
                                _notice = '已生成本机应急预案 $nextVer，可一键复制通知发群。';
                              });
                              await _OnlineRoomLocalExtras.saveContingency(
                                identity.roomId,
                                {
                                  'candidate_id': planRef.candidateId,
                                  'bump': nextBump,
                                  'nodes': opt.updatedNodes,
                                  'costs': opt.updatedCosts,
                                  'audit': _emergencyAuditLog,
                                },
                              );
                            },
                            icon: const Icon(Icons.check_rounded, size: 17),
                            label: const Text('应用应急预案'),
                          ),
                        ),
                        const SizedBox(width: 8),
                        OutlinedButton(
                          onPressed: () =>
                              setState(() => _pendingEmergency = null),
                          child: const Text('取消'),
                        ),
                      ],
                    ),
                  ],
                  if (_emergencyAuditLog.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    ..._emergencyAuditLog.map(
                      (e) => Text(
                        '• $e',
                        style: const TextStyle(
                          color: AppColors.success,
                          fontSize: 11,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                    const SizedBox(height: 6),
                    OutlinedButton.icon(
                      onPressed: () async {
                        final note =
                            '【同行计划 · 突发变更通知】\n房间：${snap.roomName}\n当前版本：$effectiveVersion\n最新调整：${_emergencyAuditLog.last}';
                        await Clipboard.setData(ClipboardData(text: note));
                        if (mounted) {
                          setState(() => _notice = '已复制变更通知，可粘贴到群聊同步。');
                        }
                      },
                      icon: const Icon(Icons.copy_rounded, size: 16),
                      label: const Text('复制变更通知发群'),
                    ),
                  ],
                ],
              ),
            ),
          if (!shared && activeCosts.isNotEmpty) ...[
            const SizedBox(height: 14),
            AppCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      const Text(
                        '费用分摊概览',
                        style: TextStyle(
                          fontSize: 14,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const Spacer(),
                      AppPill(
                        label: '合计 ¥${_formatCents(totalCents)}',
                        backgroundColor: AppColors.sky,
                        foregroundColor: AppColors.brand,
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  ...snap.members.map((m) {
                    final c = activeCosts[m.memberId] ?? 0;
                    return Padding(
                      padding: const EdgeInsets.only(bottom: 4),
                      child: Row(
                        children: [
                          Text(
                            m.displayName,
                            style: const TextStyle(fontSize: 12.5),
                          ),
                          const Spacer(),
                          Text(
                            '¥${_formatCents(c)}',
                            style: const TextStyle(
                              fontSize: 12.5,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ],
                      ),
                    );
                  }),
                ],
              ),
            ),
          ],
          const SizedBox(height: 14),
          AppCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text(
                  '出行准备清单',
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 6),
                ..._checklist.entries.map(
                  (entry) => CheckboxListTile(
                    contentPadding: EdgeInsets.zero,
                    dense: true,
                    controlAffinity: ListTileControlAffinity.leading,
                    value: entry.value,
                    title:
                        Text(entry.key, style: const TextStyle(fontSize: 12.5)),
                    onChanged: (v) =>
                        setState(() => _checklist[entry.key] = v ?? false),
                  ),
                ),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _checklistController,
                        decoration: const InputDecoration(
                          hintText: '添加自定义物品',
                          isDense: true,
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    FilledButton(
                      onPressed: () {
                        final t = _checklistController.text.trim();
                        if (t.isEmpty) return;
                        setState(() {
                          _checklist.putIfAbsent(t, () => false);
                          _checklistController.clear();
                        });
                      },
                      style: FilledButton.styleFrom(
                        minimumSize: const Size(56, 42),
                      ),
                      child: const Text('添加'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildNegotiationTab() {
    final snap = _snapshot;
    final identity = _identity!;
    final diagnostics = <String>[];
    final waitingForSummary = snap != null &&
        snap.phase == 'collecting' &&
        snap.summary == null &&
        snap.candidateBatch == null;
    if (snap?.summary != null) {
      if (snap!.summary!.commonWindows.isEmpty) {
        diagnostics.add('共同可用时间为空：成员起止时间未重叠，建议在留言区协商延长窗口。');
      }
      if (snap.summary!.commonTransports.isEmpty) {
        diagnostics.add('共同交通方式为空：建议有人放宽至地铁或拼车打车。');
      }
    }
    if (snap != null) {
      for (final c in _effectiveCandidates(snap)) {
        final reason = _ruleNotice(c['rule_result'], snap.members);
        if (reason != null) {
          diagnostics.add(
            '方案「${c['display_name'] ?? c['candidate_id']}」\n$reason',
          );
        }
      }
    }

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(18, 12, 18, 28),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          AppCard(
            backgroundColor:
                diagnostics.isEmpty ? AppColors.sky : AppColors.coralSoft,
            borderColor: diagnostics.isEmpty
                ? AppColors.skyLine
                : AppColors.roseLine,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  diagnostics.isEmpty ? '当前条件透明看板' : '冲突诊断与团队透视',
                  style: TextStyle(
                    color: diagnostics.isEmpty
                        ? AppColors.ink
                        : AppColors.coralDark,
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 6),
                if (waitingForSummary)
                  const Text(
                    '尚未汇总全组偏好。本机预演仅供参考，请以正式发布的候选为准。',
                    style: TextStyle(color: AppColors.inkSoft, fontSize: 12),
                  ),
                if (diagnostics.isEmpty && !waitingForSummary)
                  const Text(
                    '目前无硬冲突，你可在此查看本机已填偏好并与成员沟通细节。',
                    style: TextStyle(color: AppColors.inkSoft, fontSize: 12),
                  )
                else
                  ...diagnostics.map(
                    (d) => Padding(
                      padding: const EdgeInsets.only(bottom: 3),
                      child: Text(
                        '• $d',
                        style: const TextStyle(
                          color: AppColors.coralDark,
                          fontSize: 12,
                          height: 1.4,
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(height: 12),
          AppCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  '我提交的条件与成员状态',
                  style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 8),
                Text(
                  '我的时段：${_startAt == null ? '-' : RoomTime.format(_startAt!)} ~ ${_endAt == null ? '-' : RoomTime.format(_endAt!)}\n'
                  '我的预算：¥${_budgetController.text} · 交通：${_selectedTransport.isEmpty ? '未选' : _selectedTransport.map(transportDisplayName).join('、')}\n'
                  '禁忌：${_noTaboosConfirmed ? '明确无禁忌' : (_tabooController.text.isEmpty ? '未填' : _tabooController.text)}',
                  style: const TextStyle(
                    color: AppColors.ink,
                    fontSize: 12,
                    height: 1.5,
                  ),
                ),
                if (snap != null) ...[
                  const Divider(height: 16),
                  ...snap.members.map(
                    (m) => _MemberStatusRow(
                      member: m,
                      isViewer: m.memberId == snap.viewerMemberId,
                    ),
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: 12),
          AppCard(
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
                        '冲突协商留言板 · 仅本机',
                        style: TextStyle(
                          fontSize: 14,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    AppPill(
                      label: '${_messages.length} 条',
                      backgroundColor: AppColors.paper,
                      foregroundColor: AppColors.muted,
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 6,
                  children: ['时间协商', '预算调整', '交通妥协', '禁忌说明']
                      .map(
                        (t) => _OnlineChip(
                          label: t,
                          selected: _messageTopic == t,
                          onTap: () => setState(() => _messageTopic = t),
                        ),
                      )
                      .toList(),
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _messageController,
                        decoration: InputDecoration(
                          hintText: '以「${identity.displayName}」留言协调...',
                          isDense: true,
                        ),
                        onSubmitted: _addNegotiationMessage,
                      ),
                    ),
                    const SizedBox(width: 8),
                    FilledButton(
                      onPressed: () =>
                          _addNegotiationMessage(_messageController.text),
                      style: FilledButton.styleFrom(
                        minimumSize: const Size(64, 42),
                      ),
                      child: const Text('发送'),
                    ),
                  ],
                ),
                if (_messages.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  ..._messages.reversed.map(
                    (msg) => Container(
                      margin: const EdgeInsets.only(bottom: 8),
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
                            style: const TextStyle(fontSize: 12.5),
                          ),
                        ],
                      ),
                    ),
                  ),
                  OutlinedButton.icon(
                    onPressed: () async {
                      final text = _messages
                          .map((m) =>
                              '[${m.topic}] ${m.authorName}：${m.content}')
                          .join('\n');
                      await Clipboard.setData(ClipboardData(text: text));
                      if (mounted) {
                        setState(() => _notice = '已复制协商留言汇总，可发至微信群同步。');
                      }
                    },
                    icon: const Icon(Icons.copy_rounded, size: 16),
                    label: const Text('复制协商留言发群'),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _onlineWelcomeBanner() => AppCard(
        padding: const EdgeInsets.fromLTRB(18, 17, 10, 17),
        backgroundColor: AppColors.sky,
        borderColor: AppColors.skyLine,
        child: const Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('四人同行', style: TextStyle(
                    color: AppColors.ink, fontSize: 18,
                    letterSpacing: .6, fontWeight: FontWeight.w700)),
                  SizedBox(height: 6),
                  Text('各自填好偏好，再投票选路线。\n四人确认后，行程就定了。',
                    style: TextStyle(color: AppColors.inkSoft, fontSize: 12, height: 1.6)),
                ],
              ),
            ),
            SizedBox(width: 8),
            SizedBox(width: 105, height: 62, child: RiverView()),
          ],
        ),
      );

  Widget _membershipCard() => AppCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              '开始一起计划',
              style: TextStyle(
                color: AppColors.ink,
                fontSize: 18,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 4),
            const Text(
              '建房后分享邀请码，或加入朋友创建的房间。',
              style: TextStyle(color: AppColors.muted, fontSize: 12),
            ),
            const SizedBox(height: 14),
            TextField(
              controller: _displayNameController,
              textInputAction: TextInputAction.next,
              decoration: const InputDecoration(
                labelText: '你的显示名',
                prefixIcon: Icon(Icons.person_outline_rounded, size: 19),
                isDense: true,
              ),
            ),
            const SizedBox(height: 14),
            Container(
              padding: const EdgeInsets.all(4),
              decoration: BoxDecoration(
                color: AppColors.paper,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: AppColors.line),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: _ModeTabButton(
                      label: '我要建房',
                      selected: !_joiningMode,
                      onTap: () => setState(() => _joiningMode = false),
                    ),
                  ),
                  Expanded(
                    child: _ModeTabButton(
                      label: '我有邀请码',
                      selected: _joiningMode,
                      onTap: () => setState(() => _joiningMode = true),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),
            if (!_joiningMode) ...[
              const _OnlineSectionTitle('新建共享房间'),
              const Text('联机房间固定 4 人，人数选项仅用于本机预演。', style: _factLabel),
              const SizedBox(height: 8),
              TextField(
                controller: _roomNameController,
                textInputAction: TextInputAction.next,
                decoration: const InputDecoration(
                  labelText: '房间名称',
                  prefixIcon: Icon(Icons.meeting_room_outlined, size: 19),
                  isDense: true,
                ),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 6,
                children: ['兰州半日游', '周末看展', '城关轻徒步']
                    .map(
                      (preset) => ActionChip(
                        label: Text(preset),
                        visualDensity: VisualDensity.compact,
                        onPressed: () =>
                            setState(() => _roomNameController.text = preset),
                      ),
                    )
                    .toList(),
              ),
              const SizedBox(height: 10),
              const Text(
                '本机预演人数上限',
                style: TextStyle(
                  color: AppColors.ink,
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                ),
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [
                  ChoiceChip(
                    labelPadding: const EdgeInsets.symmetric(horizontal: 3),
                    label: const Text('不限人数'),
                    selected: _unlimitedMembers,
                    onSelected: (_) => setState(() {
                      _unlimitedMembers = true;
                      _customCapacityLimit = null;
                    }),
                    visualDensity: VisualDensity.compact,
                  ),
                  for (final cap in const [2, 4, 6, 8])
                    ChoiceChip(
                    labelPadding: const EdgeInsets.symmetric(horizontal: 3),
                      label: Text('$cap人'),
                      selected:
                          !_unlimitedMembers && _customCapacityLimit == cap,
                      onSelected: (_) => setState(() {
                        _unlimitedMembers = false;
                        _customCapacityLimit = cap;
                      }),
                      visualDensity: VisualDensity.compact,
                    ),
                ],
              ),
              const SizedBox(height: 10),
              OutlinedButton.icon(
                onPressed: _busy ? null : _chooseTripDate,
                icon: const Icon(Icons.calendar_month_outlined),
                label: Text('出行日期  ${_dateOnly(_tripDate)} · Asia/Shanghai'),
              ),
              const SizedBox(height: 10),
              const Text(
                  '团队路线使用 2026-12-05 的模拟交通数据。体验完整投票和变更流程请选演练日期，其他日期可能没有可用路线。',
                  style: _factLabel),
              TextButton(
                  onPressed: _busy
                      ? null
                      : () =>
                          setState(() => _tripDate = DateTime.utc(2026, 12, 5)),
                  child: const Text('使用团队演练日期 · 2026-12-05')),
              FilledButton.icon(
                onPressed:
                    _busy || _server.isEmpty || _pendingOperation != null ? null : _createRoom,
                icon: const Icon(Icons.add_home_work_outlined),
                label: const Text('创建房间'),
              ),
            ] else ...[
              const _OnlineSectionTitle('加入已有房间'),
              const SizedBox(height: 8),
              TextField(
                controller: _inviteController,
                textCapitalization: TextCapitalization.characters,
                decoration: const InputDecoration(
                  labelText: '邀请码',
                  prefixIcon: Icon(Icons.key_outlined, size: 19),
                  isDense: true,
                ),
              ),
              const SizedBox(height: 12),
              FilledButton.icon(
                onPressed:
                    _busy || _server.isEmpty || _pendingOperation != null ? null : _joinRoom,
                icon: const Icon(Icons.group_add_outlined),
                label: const Text('输入邀请码加入'),
              ),
            ],
            if (_busy) ...[
              const SizedBox(height: 12),
              const LinearProgressIndicator(color: AppColors.brand),
            ],
          ],
        ),
      );

  Widget _pendingCard() {
    final pending = _pendingOperation!;
    final kind = pending.kind == 'create' ? '建房' : '加入房间';
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: AppCard(
        backgroundColor: AppColors.amberSoft,
        borderColor: AppColors.sandLine,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              '上次请求尚未确认结果',
              style: TextStyle(
                color: AppColors.ink,
                fontWeight: FontWeight.w700,
                fontSize: 15,
              ),
            ),
            const SizedBox(height: 5),
            const Text(
              '为避免重复创建身份，重试时会沿用原请求和同一个幂等键。',
              style: TextStyle(color: AppColors.muted, fontSize: 12),
            ),
            const SizedBox(height: 10),
            FilledButton.icon(
              onPressed: _busy ? null : _retryPendingOperation,
              icon: const Icon(Icons.replay_rounded),
              label: Text('重试$kind'),
            ),
            TextButton(
                onPressed: _busy
                    ? null
                    : () async {
                        if (!await _ask(
                                context,
                                '放弃重试？',
                                '若服务已完成请求，放弃后可能无法找回该身份，已占名额也不会释放。建议先重试。',
                                '放弃请求') ||
                            !mounted) {
                          return;
                        }
                        setState(() => _busy = true);
                        try {
                          await _store!.clearPendingOperation();
                          if (mounted) {
                            setState(() {
                              _resetEntryFields();
                              _tripDate = RoomTime.toWallTime(DateTime.now());
                              _pendingOperation = null;
                              _error = null;
                            });
                          }
                        } on Object catch (e) {
                          _reportError(e);
                        } finally {
                          if (mounted) setState(() => _busy = false);
                        }
                      },
                child: const Text('放弃重试并重新设置服务')),
          ],
        ),
      ),
    );
  }

  Widget _roomCard() {
    final identity = _identity!;
    final snapshot = _snapshot;
    final progress = snapshot == null
        ? null
        : '${snapshot.submittedCount}/${snapshot.requiredCount}';
    return AppCard(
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
                      snapshot?.roomName ?? '房间 ${identity.roomId}',
                      style: const TextStyle(
                        color: AppColors.ink,
                        fontSize: 18,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      '共享房间 · ${identity.tripDate ?? snapshot?.tripDate ?? ''}',
                      style: const TextStyle(
                        color: AppColors.muted,
                        fontSize: 12,
                      ),
                    ),
                  ],
                ),
              ),
              if (progress != null)
                AppPill(
                  label: '$progress 已提交',
                  backgroundColor: AppColors.sky,
                  foregroundColor: AppColors.brand,
                ),
            ],
          ),
          const SizedBox(height: 12),
          _FactRow(label: '房间编号', value: identity.roomId),
          _FactRow(
            label: '本机身份',
            value:
                '${identity.displayName} · ${identity.memberId}${identity.role == 'organizer' ? ' · 发起人' : ''}',
          ),
          _FactRow(
            label: '出行时区',
            value: snapshot?.timezone ?? 'Asia/Shanghai',
          ),
          if (snapshot != null)
            _FactRow(
              label: '本机预演',
              value: _unlimitedMembers
                  ? '不限人数（当前 ${snapshot.members.length} 人）'
                  : '限 ${_customCapacityLimit ?? snapshot.requiredCount} 人（当前 ${snapshot.members.length} 人）',
            ),
          if (snapshot != null)
            _FactRow(
                label: '共享房间',
                value:
                    '${snapshot.members.length}/${snapshot.capacity} 人 · ${snapshot.tripDate}'),
          if (identity.inviteCode != null) ...[
            const SizedBox(height: 8),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
              decoration: BoxDecoration(
                color: AppColors.paper,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: AppColors.line),
              ),
              child: Row(
                children: [
                  const Text('邀请码', style: _factLabel),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      identity.inviteCode!,
                      style: const TextStyle(
                        color: AppColors.ink,
                        fontSize: 15.5,
                        fontWeight: FontWeight.w800,
                        letterSpacing: 1.6,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: '复制邀请码',
                    visualDensity: VisualDensity.compact,
                    onPressed: () async {
                      await Clipboard.setData(
                        ClipboardData(text: identity.inviteCode!),
                      );
                      if (mounted) setState(() => _notice = '邀请码已复制。');
                    },
                    icon: const Icon(Icons.copy_rounded, size: 17),
                  ),
                  TextButton(
                    onPressed: () async {
                      final text =
                          '请打开「同行计划·测试」，向主持人核对本场服务后，输入邀请码：${identity.inviteCode!}';
                      await Clipboard.setData(ClipboardData(text: text));
                      if (mounted) {
                        setState(() => _notice = '邀请文案已复制，请只发给本组成员。');
                      }
                    },
                    style: TextButton.styleFrom(
                      visualDensity: VisualDensity.compact,
                      foregroundColor: AppColors.brand,
                    ),
                    child: const Text(
                      '分享文案',
                      style: TextStyle(
                        fontSize: 11.5,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
          const SizedBox(height: 12),
          if (snapshot == null)
            const Text(
              '尚未取得快照。点击刷新重试。',
              style: TextStyle(color: AppColors.muted, fontSize: 12),
            )
          else ...[
            if (_snapshotStale)
              const Padding(
                padding: EdgeInsets.only(bottom: 8),
                child: Text(
                  '当前显示上次成功读取的快照，内容可能已过期。',
                  style: TextStyle(color: AppColors.amber, fontSize: 11.5),
                ),
              ),
            ClipRRect(
              borderRadius: BorderRadius.circular(9),
              child: LinearProgressIndicator(
                value: snapshot.requiredCount == 0
                    ? 0
                    : snapshot.submittedCount / snapshot.requiredCount,
                minHeight: 7,
                color: AppColors.brand,
                backgroundColor: AppColors.accentSoft,
              ),
            ),
            const SizedBox(height: 10),
            ...snapshot.members.map(
              (member) => _MemberStatusRow(
                member: member,
                isViewer: member.memberId == snapshot.viewerMemberId,
              ),
            ),
            const SizedBox(height: 10),
            _summaryPanel(snapshot),
            if (snapshot.candidateBatch == null &&
                snapshot.phase == 'collecting' &&
                snapshot.submittedCount == snapshot.requiredCount)
              const _MessageCard('成员偏好已齐，请发起人生成共享候选。'),
            if (_effectiveCandidates(snapshot).isNotEmpty) ...[
              const SizedBox(height: 12),
              Row(
                children: [
                  _OnlineSectionTitle(snapshot.candidateBatch == null
                      ? '本机预演方案'
                      : '房间候选方案'),
                  const Spacer(),
                  TextButton(
                    onPressed: () => setState(() => _tab = 1),
                    child: Text(
                      '去评分与投票 (${_effectiveCandidates(snapshot).length})',
                      style: const TextStyle(fontSize: 12),
                    ),
                  ),
                ],
              ),
            ],
            if (identity.role == 'organizer' &&
                snapshot.phase == 'collecting') ...[
              const SizedBox(height: 10),
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  onPressed: _blocked ||
                          (!_unlimitedMembers &&
                              snapshot.submittedCount != snapshot.requiredCount)
                      ? null
                      : _publishCandidates,
                  icon: const Icon(Icons.auto_awesome_outlined),
                  label: Text(_unlimitedMembers &&
                          snapshot.submittedCount != snapshot.requiredCount
                      ? '生成本机预演'
                      : '生成候选方案'),
                ),
              ),
              if (!_unlimitedMembers &&
                  snapshot.submittedCount != snapshot.requiredCount)
                const Padding(
                  padding: EdgeInsets.only(top: 5),
                  child: Text(
                    '全部成员提交偏好后，房主即可生成候选方案。',
                    style: TextStyle(color: AppColors.muted, fontSize: 11),
                  ),
                ),
            ],
          ],
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 7,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              OutlinedButton.icon(
                onPressed: _busy || _refreshing ? null : () => _refresh(),
                icon: const Icon(Icons.refresh_rounded, size: 17),
                label: Text(_refreshing ? '同步中…' : '刷新快照'),
              ),
              FilterChip(
                label: const Text('自动同步'),
                selected: _autoSync,
                onSelected: _toggleAutoSync,
                visualDensity: VisualDensity.compact,
              ),
              FilterChip(
                label: const Text('自动预演'),
                selected: _autoGenerateCandidates,
                onSelected: (v) => setState(() => _autoGenerateCandidates = v),
                visualDensity: VisualDensity.compact,
              ),
              TextButton.icon(
                onPressed: _busy || _refreshing ? null : _forgetIdentity,
                icon: const Icon(Icons.logout_rounded, size: 17),
                label: const Text('清除本机凭证'),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _summaryPanel(RoomSnapshot snapshot) {
    final summary = snapshot.summary;
    if (summary == null) {
      return const _SummaryTile(
        title: '共同条件汇总',
        text: '四位成员都提交后显示；每个人仍以自己的原始偏好为准。',
      );
    }
    final windows = summary.commonWindows.isEmpty
        ? '目前没有共同可用时间'
        : summary.commonWindows
            .map(
              (window) =>
                  '${RoomTime.format(window.start)}–${RoomTime.format(window.end)}',
            )
            .join('、');
    final transports = summary.commonTransports.isEmpty
        ? '目前没有共同交通方式'
        : summary.commonTransports.map(transportDisplayName).join('、');
    return _SummaryTile(
      title: '四人共同条件 · 仅用于快照展示',
      text:
          '时间：$windows\n交通：$transports\n最低个人预算：¥${_formatCents(summary.minimumBudgetCents)}（含往返）',
    );
  }

  Widget _preferenceCard() {
    final snapshot = _snapshot;
    final alreadySubmitted = snapshot?.members.any(
          (member) =>
              member.memberId == _identity!.memberId &&
              member.submissionStatus == 'submitted',
        ) ??
        false;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            alreadySubmitted ? '修改我的偏好' : '填写我的偏好',
            style: const TextStyle(
              color: AppColors.ink,
              fontSize: 17,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 5),
          const Text(
            '提交完整表单只更新本机身份；预算按个人口径并包含往返交通。',
            style: TextStyle(color: AppColors.muted, fontSize: 12),
          ),
          const SizedBox(height: 14),
          OutlinedButton.icon(
            onPressed: _blocked ? null : _extractDraft,
            icon: const Icon(Icons.auto_awesome_outlined),
            label: const Text('用一句话填写偏好'),
          ),
          ..._draftHints(_DraftField.general),
          const SizedBox(height: 8),
          if (snapshot?.tripDate == '2026-12-05')
            TextButton.icon(
                onPressed: _blocked ? null : _rehearse,
                icon: const Icon(Icons.umbrella_outlined),
                label: const Text('填入我的降雨演练样例')),
          const _OnlineSectionTitle('可出行时间 · Asia/Shanghai'),
          const SizedBox(height: 7),
          Row(
            children: [
              Expanded(child: _timeButton('最早出发', _startAt, true)),
              const SizedBox(width: 8),
              Expanded(child: _timeButton('最晚返程', _endAt, false)),
            ],
          ),
          ..._draftHints(_DraftField.time),
          const SizedBox(height: 13),
          ..._draftHints(_DraftField.budget),
          TextField(
            key: const Key('online-budget'),
            controller: _budgetController,
            onChanged: (_) => _draftTouched = true,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            inputFormatters: [
              FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
            ],
            decoration: const InputDecoration(
              labelText: '个人预算上限（元）',
              helperText: '含往返交通，每人分别填写；最多两位小数。',
              isDense: true,
            ),
          ),
          const SizedBox(height: 6),
          Wrap(
            spacing: 6,
            children: [60, 80, 100, 120]
                .map(
                  (yuan) => ActionChip(
                    label: Text('¥$yuan'),
                    visualDensity: VisualDensity.compact,
                    onPressed: () => setState(() {
                      _draftTouched = true;
                      _budgetController.text = '$yuan';
                    }),
                  ),
                )
                .toList(),
          ),
          const SizedBox(height: 13),
          const _OnlineSectionTitle('可接受的交通方式'),
          ..._draftHints(_DraftField.transport),
          const SizedBox(height: 5),
          Wrap(
            spacing: 7,
            runSpacing: 5,
            children: TransportCodes.canonical.map((code) {
              return FilterChip(
                label: Text(transportDisplayName(code)),
                selected: _selectedTransport.contains(code),
                onSelected: (selected) => setState(() {
                  _draftTouched = true;
                  if (selected) {
                    _selectedTransport.add(code);
                  } else {
                    _selectedTransport.remove(code);
                  }
                }),
              );
            }).toList(),
          ),
          const SizedBox(height: 11),
          const _OnlineSectionTitle('不想去的地点'),
          ..._draftHints(_DraftField.taboo),
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            dense: true,
            value: _noTaboosConfirmed,
            title: const Text('我明确没有地点禁忌'),
            controlAffinity: ListTileControlAffinity.leading,
            onChanged: (value) => setState(() {
              _draftTouched = true;
              _noTaboosConfirmed = value ?? false;
              if (_noTaboosConfirmed) _tabooController.clear();
            }),
          ),
          if (!_noTaboosConfirmed) ...[
            TextField(
              controller: _tabooController,
              onChanged: (_) => _draftTouched = true,
              decoration: const InputDecoration(
                labelText: '填写不想去的地点标签',
                hintText: '多个标签用逗号分开',
                isDense: true,
              ),
            ),
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 4,
              children: ['摄影体验馆', '户外广场', '展览馆', '商场', '黄河边', '博物馆']
                  .map(
                    (label) => ActionChip(
                      label: Text('+ $label'),
                      visualDensity: VisualDensity.compact,
                      onPressed: () =>
                          _toggleControllerTag(_tabooController, label),
                    ),
                  )
                  .toList(),
            ),
          ],
          const SizedBox(height: 11),
          ..._draftHints(_DraftField.interest),
          TextField(
            controller: _interestController,
            onChanged: (_) => _draftTouched = true,
            decoration: const InputDecoration(
              labelText: '感兴趣的活动（可选）',
              hintText: '例如：摄影、看电影',
              isDense: true,
            ),
          ),
          const SizedBox(height: 6),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: ['摄影', '看电影', '逛街', '户外', '展览', '博物馆', '手作']
                .map(
                  (label) => ActionChip(
                    label: Text('+ $label'),
                    visualDensity: VisualDensity.compact,
                    onPressed: () =>
                        _toggleControllerTag(_interestController, label),
                  ),
                )
                .toList(),
          ),
          const SizedBox(height: 14),
          ..._draftHints(_DraftField.mustVisit),
          TextField(
              controller: _mustVisit,
              onChanged: (_) => _draftTouched = true,
              decoration: const InputDecoration(
                  labelText: '必去地点标签（可选）', hintText: '例如：图书馆、地标')),
          const SizedBox(height: 12),
          FilledButton.icon(
            onPressed: _blocked ? null : _savePreferences,
            icon: const Icon(Icons.cloud_upload_outlined),
            label: Text(alreadySubmitted ? '保存修改并刷新' : '提交我的偏好'),
          ),
          if (_busy) ...[
            const SizedBox(height: 10),
            const LinearProgressIndicator(color: AppColors.brand),
          ],
        ],
      ),
    );
  }

  Iterable<Widget> _draftHints(_DraftField field) sync* {
    for (final question in _questions) {
      final isStart = question.field == _DraftField.start;
      final isEnd = question.field == _DraftField.end;
      if (field == _DraftField.time && (isStart || isEnd)) {
        yield TextButton.icon(
          onPressed: _blocked ? null : () => _chooseRoomTime(isStart),
          icon: const Icon(Icons.edit_calendar_outlined),
          label: Text(question.text),
          style: TextButton.styleFrom(alignment: Alignment.centerLeft),
        );
      } else if (question.field == field) {
        yield Text(question.text,
            style: const TextStyle(color: AppColors.amber));
      }
    }
  }

  Widget _timeButton(String label, DateTime? value, bool isStart) =>
      OutlinedButton(
        onPressed: _busy ? null : () => _chooseRoomTime(isStart),
        style: OutlinedButton.styleFrom(
          padding: const EdgeInsets.symmetric(vertical: 11, horizontal: 10),
          alignment: Alignment.centerLeft,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              label,
              style: const TextStyle(color: AppColors.muted, fontSize: 11),
            ),
            const SizedBox(height: 4),
            Text(
              value == null ? '选择日期与时间' : RoomTime.format(value),
              style: const TextStyle(
                color: AppColors.ink,
                fontWeight: FontWeight.w700,
                fontSize: 12,
              ),
            ),
          ],
        ),
      );
}

class _OnlineChip extends StatelessWidget {
  const _OnlineChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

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

class _ModeTabButton extends StatelessWidget {
  const _ModeTabButton({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 160),
          padding: const EdgeInsets.symmetric(vertical: 9),
          decoration: BoxDecoration(
            color: selected ? AppColors.accentSoft : Colors.transparent,
            borderRadius: BorderRadius.circular(8),
          ),
          child: Center(
            child: Text(
              label,
              style: TextStyle(
                color: selected ? AppColors.inkSoft : AppColors.muted,
                fontSize: 12.5,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
        ),
      );
}

String _onlinePlaceName(String tag) => switch (tag) {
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

String _dateOnly(DateTime value) => '${value.year.toString().padLeft(4, '0')}-'
    '${value.month.toString().padLeft(2, '0')}-'
    '${value.day.toString().padLeft(2, '0')}';

String _formatCents(int cents) =>
    '${cents ~/ 100}${cents % 100 == 0 ? '' : '.${(cents % 100).toString().padLeft(2, '0')}'}';

class _OnlineSectionTitle extends StatelessWidget {
  const _OnlineSectionTitle(this.title);

  final String title;

  @override
  Widget build(BuildContext context) => Text(
        title,
        style: const TextStyle(
          color: AppColors.ink,
          fontSize: 13,
          fontWeight: FontWeight.w700,
        ),
      );
}

class _FactRow extends StatelessWidget {
  const _FactRow({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 6),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SizedBox(width: 84, child: Text(label, style: _factLabel)),
            Expanded(
              child: Text(
                value,
                style: const TextStyle(
                  color: AppColors.ink,
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
        ),
      );
}

const _factLabel = TextStyle(color: AppColors.muted, fontSize: 12);

class _MemberStatusRow extends StatelessWidget {
  const _MemberStatusRow({required this.member, required this.isViewer});

  final RoomMember member;
  final bool isViewer;

  @override
  Widget build(BuildContext context) {
    final submitted = member.submissionStatus == 'submitted';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        children: [
          AppMemberAvatar(
            name: member.displayName,
            color: AppColors.avatarColor(member.memberId),
            size: 26,
            completed: submitted,
            showBadge: true,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              '${member.displayName} · ${member.memberId}${member.role == 'organizer' ? ' · 发起人' : ''}${isViewer ? ' · 本机' : ''}',
              style: const TextStyle(
                color: AppColors.ink,
                fontSize: 12.5,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
          AppPill(
            label: submitted ? '已提交' : '待提交',
            backgroundColor:
                submitted ? AppColors.successSoft : AppColors.paper,
            foregroundColor: submitted ? AppColors.success : AppColors.muted,
            fontSize: 10.5,
          ),
        ],
      ),
    );
  }
}

class _SummaryTile extends StatelessWidget {
  const _SummaryTile({required this.title, required this.text});

  final String title;
  final String text;

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        padding: const EdgeInsets.all(13),
        decoration: BoxDecoration(
          color: AppColors.sky,
          borderRadius: BorderRadius.circular(10),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              title,
              style: const TextStyle(
                color: AppColors.ink,
                fontSize: 12,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 5),
            Text(
              text,
              style: const TextStyle(
                color: AppColors.ink,
                fontSize: 12,
                height: 1.55,
              ),
            ),
          ],
        ),
      );
}

class _MessageCard extends StatelessWidget {
  const _MessageCard(this.message, {this.isError = false});

  final String message;
  final bool isError;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(13),
        decoration: BoxDecoration(
          color: isError ? AppColors.coralSoft : AppColors.sky,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(
            color: isError ? AppColors.roseLine : AppColors.skyLine,
          ),
        ),
        child: Text(
          message,
          style: TextStyle(
            color: isError ? AppColors.coralDark : AppColors.inkSoft,
            fontSize: 12,
            fontWeight: FontWeight.w600,
            height: 1.4,
          ),
        ),
      );
}
