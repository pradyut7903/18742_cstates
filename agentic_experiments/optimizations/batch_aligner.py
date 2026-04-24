import threading

class DynamicBatchAligner:
    """
    Approach C: Orchestrator-Space Batch Alignment
    Forces asynchronous agent threads to pause and group their LLM requests.
    This creates 'mega-idle' windows on the CPU, guaranteeing package-level C6 penetration.
    """
    def __init__(self, batch_size=4, timeout=0.05):
        self.batch_size = batch_size
        self.timeout = timeout
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.waiting = 0
        self.epoch = 0

    def wait_for_alignment(self):
        """Blocks the thread until 'batch_size' threads arrive, or 'timeout' is reached."""
        with self.cond:
            self.waiting += 1
            if self.waiting >= self.batch_size:
                # We reached the batch size! Release everyone.
                self.waiting = 0
                self.epoch += 1
                self.cond.notify_all()
            else:
                my_epoch = self.epoch
                self.cond.wait(timeout=self.timeout)
                # If we woke up due to timeout (epoch hasn't changed), release everyone.
                if self.epoch == my_epoch: 
                    self.waiting = 0
                    self.epoch += 1
                    self.cond.notify_all()

# Global instance (will be configured by the workload script if enabled)
aligner = None
