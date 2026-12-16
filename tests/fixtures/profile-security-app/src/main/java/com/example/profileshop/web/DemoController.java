package com.example.profileshop.web;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

// One endpoint per security rule, so the scan can check that each
// endpoint lands under exactly one rule and the rule carries its
// profile condition.
@RestController
public class DemoController {

    @GetMapping("/api-docs/swagger-ui")
    public String docs() {
        return "profileshop-demo";
    }

    @GetMapping("/actuator/health")
    public String health() {
        return "profileshop-demo";
    }

    @GetMapping("/api/public/info")
    public String publicInfo() {
        return "profileshop-demo";
    }

    @GetMapping("/api/staging/ping")
    public String stagingPing() {
        return "profileshop-demo";
    }

    @GetMapping("/api/orders")
    public String orders() {
        return "profileshop-demo";
    }
}
