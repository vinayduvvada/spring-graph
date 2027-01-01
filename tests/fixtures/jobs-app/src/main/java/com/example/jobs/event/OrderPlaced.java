package com.example.jobs.event;

public class OrderPlaced {
    private final long orderId;
    private final long total;

    public OrderPlaced(long orderId, long total) {
        this.orderId = orderId;
        this.total = total;
    }

    public long getOrderId() {
        return orderId;
    }

    public long getTotal() {
        return total;
    }
}
