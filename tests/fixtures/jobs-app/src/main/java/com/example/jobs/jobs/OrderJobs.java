package com.example.jobs.jobs;

import com.example.jobs.event.OrderCancelled;
import com.example.jobs.event.OrderPlaced;
import java.util.concurrent.TimeUnit;
import org.springframework.context.event.EventListener;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.scheduling.annotation.Schedules;
import org.springframework.stereotype.Component;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;

@Component
public class OrderJobs {

    @Scheduled(cron = "0 0 2 * * *", zone = "UTC")
    public void nightlyReport() {
    }

    @Scheduled(fixedRate = 5000, initialDelayString = "${app.warmup:1000}",
            timeUnit = TimeUnit.SECONDS)
    public void pollOrders() {
    }

    @Schedules({
            @Scheduled(cron = "0 0 3 * * *"),
            @Scheduled(fixedDelayString = "${app.cleanup-delay:30s}")
    })
    public void cleanup() {
    }

    @EventListener(classes = {OrderPlaced.class, OrderCancelled.class},
            condition = "#event.total > 100")
    public void onOrderEvent(OrderPlaced event) {
    }

    @TransactionalEventListener(phase = TransactionPhase.AFTER_ROLLBACK,
            fallbackExecution = true)
    public void onOrderPlaced(OrderPlaced event) {
    }

    @KafkaListener(topics = {"orders", "order-updates"},
            groupId = "${app.group:orders-app}", concurrency = "3")
    public void onOrderMessage(String message) {
    }

    @KafkaListener(topicPattern = "orders-.*", groupId = "orders-pattern")
    public void onOrderPattern(String message) {
    }
}
