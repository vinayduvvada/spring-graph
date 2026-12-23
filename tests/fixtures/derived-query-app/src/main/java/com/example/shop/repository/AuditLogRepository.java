package com.example.shop.repository;

import com.example.shop.model.AuditLog;
import java.time.Instant;
import java.util.List;

public interface AuditLogRepository extends BaseRepository<AuditLog, Long> {

    List<AuditLog> findByActionAndOccurredAtAfter(String action, Instant occurredAt);
}
