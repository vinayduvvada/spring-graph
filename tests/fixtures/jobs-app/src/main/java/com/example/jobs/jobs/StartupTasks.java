package com.example.jobs.jobs;

import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;

public class StartupTasks {

    @EventListener
    public void onReady(ApplicationReadyEvent event) {
    }
}
