package com.example.bookstore.repository;

import com.example.bookstore.model.Order;
import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.stereotype.Repository;

@Repository
public interface OrderRepository extends JpaRepository<Order, Long> {

    List<Order> findByStatus(String status);

    @Query(value = "SELECT o.* FROM orders o JOIN customers c ON o.customer_id = c.id WHERE c.email = :email", nativeQuery = true)
    List<Order> findByCustomerEmail(@Param("email") String email);
}
