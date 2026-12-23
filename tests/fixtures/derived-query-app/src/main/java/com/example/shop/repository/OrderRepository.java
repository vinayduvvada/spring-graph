package com.example.shop.repository;

import com.example.shop.model.Order;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.Collection;
import java.util.List;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public interface OrderRepository extends JpaRepository<Order, Long> {

    List<Order> findByCustomerEmailAddress(String emailAddress);

    List<Order> findByCustomer_EmailAddress(String emailAddress);

    List<Order> findDistinctTop3ByStatusAndTotalAmountGreaterThanOrderByCreatedAtDesc(
            String status, BigDecimal totalAmount);

    List<Order> findByStatusIn(Collection<String> statuses);

    List<Order> findByTotalAmountBetween(BigDecimal low, BigDecimal high);

    List<Order> findByCustomerIsNull();

    @Modifying
    @Transactional
    void deleteByCreatedAtBefore(Instant createdAt);

    List<Order> findByItemsQuantityGreaterThan(int quantity);

    Page<Order> findByStatus(String status, Pageable pageable);

    @Query("SELECT o FROM Order o WHERE o.customer.name = :name")
    List<Order> findByCustomerName(String name);

    List<Order> searchOrders(String text);

    default List<Order> findByStatusOrTotalAmountLessThan(
            String status, BigDecimal totalAmount) {
        return findByStatusIn(List.of(status));
    }
}
