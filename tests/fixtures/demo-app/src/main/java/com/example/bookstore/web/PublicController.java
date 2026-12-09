package com.example.bookstore.web;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class PublicController {

    @GetMapping("/api/public/info")
    public String publicInfo() {
        return "bookstore-demo";
    }
}
