package com.example.shop.model;

import jakarta.persistence.Column;
import jakarta.persistence.Embeddable;

@Embeddable
public class Address {

    private String city;

    @Column(name = "zip_code")
    private String zipCode;
}
