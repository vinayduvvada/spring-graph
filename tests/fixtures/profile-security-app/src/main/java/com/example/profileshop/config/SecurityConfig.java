package com.example.profileshop.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.Environment;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.web.SecurityFilterChain;

// Synthetic config for testing profile-conditional rules. The docs and
// actuator rules only exist in one profile branch each, so a scan must
// record the branch condition instead of reporting them as overlaps.
@Configuration
@EnableWebSecurity
public class SecurityConfig {

    private final Environment environment;

    public SecurityConfig(Environment environment) {
        this.environment = environment;
    }

    @Bean
    public SecurityFilterChain filterChain(HttpSecurity http) throws Exception {
        boolean prod = environment.matchesProfiles("prod");
        http.authorizeHttpRequests(auth -> {
            auth.requestMatchers("/api/public/**").permitAll();
            if (prod) {
                auth.requestMatchers("/api-docs/**").hasRole("ADMIN");
                auth.requestMatchers("/actuator/**").denyAll();
            } else {
                auth.requestMatchers("/api-docs/**").permitAll();
                auth.requestMatchers("/actuator/**").permitAll();
            }
            if (environment.matchesProfiles("staging")) {
                auth.requestMatchers("/api/staging/**").permitAll();
            }
            auth.anyRequest().authenticated();
        });
        return http.build();
    }
}
