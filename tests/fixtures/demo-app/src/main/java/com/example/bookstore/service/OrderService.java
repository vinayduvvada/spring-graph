package com.example.bookstore.service;

import com.example.bookstore.model.Customer;
import com.example.bookstore.model.Order;
import com.example.bookstore.repository.CustomerRepository;
import com.example.bookstore.repository.OrderRepository;
import java.util.List;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class OrderService {

    private final OrderRepository orderRepository;
    private final CustomerRepository customerRepository;

    public OrderService(OrderRepository orderRepository, CustomerRepository customerRepository) {
        this.orderRepository = orderRepository;
        this.customerRepository = customerRepository;
    }

    public List<Order> findAll() {
        return orderRepository.findAll();
    }

    public Order findById(Long id) {
        return orderRepository.findById(id).orElseThrow();
    }

    public List<Order> findByStatus(String status) {
        return orderRepository.findByStatus(status);
    }

    @Transactional
    public Order placeOrder(Long customerId, Order order) {
        Customer customer = customerRepository.findById(customerId).orElseThrow();
        order.setCustomer(customer);
        return orderRepository.save(order);
    }

    @Scheduled(cron = "0 0 2 * * *")
    public void nightlyReport() {
        orderRepository.count();
    }
}
