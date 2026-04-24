import os
import struct

class QoSManager:
    """
    Approach A: Application-Driven C-State Hinting via pm_qos
    Writes to /dev/cpu_dma_latency to restrict C-states during latency-sensitive operations.
    """
    def __init__(self):
        self.fd = None
        self.dev_file = "/dev/cpu_dma_latency"

    def require_low_latency(self, max_us=0):
        """Forces the CPU to stay awake (C0/C1) to avoid C6 wakeup penalties."""
        if not os.path.exists(self.dev_file):
            return
        if self.fd is None:
            try:
                self.fd = os.open(self.dev_file, os.O_WRONLY)
            except PermissionError:
                return # Ignore if not running as root
        try:
            os.write(self.fd, struct.pack("i", max_us))
        except Exception:
            pass

    def allow_deep_sleep(self):
        """Closes the FD to remove the constraint, allowing deep C-states (C6)."""
        if self.fd is not None:
            try:
                os.close(self.fd)
            except Exception:
                pass
            self.fd = None

    def __enter__(self):
        self.require_low_latency()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.allow_deep_sleep()

# Global instance
qos = QoSManager()
