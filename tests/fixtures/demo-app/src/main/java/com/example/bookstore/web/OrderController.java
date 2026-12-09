package com.example.bookstore.web;

import com.example.bookstore.model.Order;
import com.example.bookstore.service.OrderService;
import java.util.List;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/orders")
public class OrderController {

    private final OrderService orderService;

    public OrderController(OrderService orderService) {
        this.orderService = orderService;
    }

    @GetMapping
    public List<Order> listOrders() {
        return orderService.findAll();
    }

    @GetMapping("/{id}")
    public Order getOrder(@PathVariable Long id) {
        return orderService.findById(id);
    }

    @GetMapping("/search")
    public List<Order> searchOrders(@RequestParam String status) {
        return orderService.findByStatus(status);
    }

    @PostMapping
    @PreAuthorize("hasRole('ADMIN')")
    public Order createOrder(@RequestBody Order order, @RequestParam Long customerId) {
        return orderService.placeOrder(customerId, order);
    }
}
