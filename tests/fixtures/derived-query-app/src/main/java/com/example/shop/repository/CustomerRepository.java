package com.example.shop.repository;

import com.example.shop.model.Customer;
import java.util.List;
import java.util.Optional;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

@Repository
public interface CustomerRepository extends JpaRepository<Customer, Long> {

    Optional<Customer> findByEmailAddressIgnoreCase(String emailAddress);

    List<Customer> findByBrandAndLogin(String brand, String login);

    List<Customer> findByAddressCityAndActiveTrue(String city);

    List<Customer> findByNameContainingIgnoreCase(String name);

    long countByStatusOrActiveFalse(String status);

    boolean existsByEmailAddress(String emailAddress);

    List<Customer> findByStatusAndNameAllIgnoreCase(String status, String name);

    List<Customer> findByCreatedBy(String createdBy);
}
