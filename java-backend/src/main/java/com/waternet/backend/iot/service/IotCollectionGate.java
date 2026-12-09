package com.waternet.backend.iot.service;

import com.waternet.backend.iot.config.IotProperties;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.Optional;

/** Cloud demo collection is permitted only while the host renews a short lease. */
@Component
public class IotCollectionGate {
    private final IotProperties properties;
    private final Path leasePath;

    public IotCollectionGate(IotProperties properties,
                             @Value("${WATERNET_IOT_LEASE_FILE:}") String leaseFile) {
        this.properties = properties;
        this.leasePath = leaseFile.isBlank() ? null : Path.of(leaseFile);
    }

    public boolean isOpen() {
        if (!properties.isEnabled()) {
            return false;
        }
        if (leasePath == null) {
            return true;
        }
        try {
            long expiresAt = Long.parseLong(Files.readString(leasePath).strip());
            long now = Instant.now().getEpochSecond();
            return expiresAt > now && expiresAt <= now + 45;
        } catch (IOException | NumberFormatException ex) {
            return false;
        }
    }

    public boolean isManaged() {
        return leasePath != null;
    }

    public Optional<LocalDateTime> currentStart() {
        if (!isManaged() || !isOpen()) {
            return Optional.empty();
        }
        try {
            long started = Long.parseLong(Files.readString(leasePath.resolveSibling("started-at")).strip());
            return Optional.of(LocalDateTime.ofInstant(Instant.ofEpochSecond(started), ZoneId.systemDefault()));
        } catch (IOException | NumberFormatException ex) {
            return Optional.empty();
        }
    }
}
