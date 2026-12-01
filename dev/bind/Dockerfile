FROM internetsystemsconsortium/bind9:9.20
COPY named.conf /etc/bind/named.conf
COPY --chown=bind:bind dev.test.zone noaxfr.test.zone /var/lib/bind/
