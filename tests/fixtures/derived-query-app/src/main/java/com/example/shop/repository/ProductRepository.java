package com.example.shop.repository;

import com.example.shop.model.Product;
import java.math.BigDecimal;
import java.util.List;
import java.util.Optional;
import org.springframework.data.repository.Repository;

public interface ProductRepository extends Repository<Product, Long> {

    Optional<Product> findBySku(String sku);

    List<Product> findByPriceLessThanEqualOrderByPriceAsc(BigDecimal price);
}
