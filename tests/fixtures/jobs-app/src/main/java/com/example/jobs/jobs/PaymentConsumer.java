package com.example.jobs.jobs;

import org.springframework.kafka.annotation.KafkaHandler;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

@Component
@KafkaListener(topics = "payments", groupId = "payments-app")
public class PaymentConsumer {

    @KafkaHandler
    public void onPayment(String message) {
    }

    @KafkaHandler(isDefault = true)
    public void onOther(Object message) {
    }
}
