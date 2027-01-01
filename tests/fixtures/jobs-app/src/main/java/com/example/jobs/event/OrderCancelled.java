package com.example.jobs.event;

public class OrderCancelled {
    private final long orderId;

    public OrderCancelled(long orderId) {
        this.orderId = orderId;
    }

    public long getOrderId() {
        return orderId;
    }
}
