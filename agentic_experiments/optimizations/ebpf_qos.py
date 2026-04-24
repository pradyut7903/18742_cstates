#!/usr/bin/env python3
"""
Approach B: eBPF-based QoS Manager
Requires: python3-bpfcc (bcc tools) and root privileges.

This script hooks into TCP send/recv for the vLLM server port (8000).
When a request is sent, it allows deep sleep.
When a response is received, it enforces low latency for the CPU processing the tool.
"""
import sys
import os
import struct
import time

try:
    from bcc import BPF
except ImportError:
    print("Warning: bcc module not found. eBPF daemon will not run.")
    print("Install via: sudo apt-get install python3-bpfcc")
    sys.exit(0)

bpf_text = """
#include <uapi/linux/ptrace.h>
#include <net/sock.h>
#include <bcc/proto.h>

BPF_PERF_OUTPUT(events);

struct event_t {
    u32 pid;
    u32 type; // 1 = send (start LLM wait), 2 = recv (end LLM wait)
};

int trace_tcp_sendmsg(struct pt_regs *ctx, struct sock *sk, struct msghdr *msg, size_t size) {
    u16 dport = sk->__sk_common.skc_dport;
    if (ntohs(dport) == 8000) { // vLLM port
        struct event_t event = {};
        event.pid = bpf_get_current_pid_tgid() >> 32;
        event.type = 1;
        events.perf_submit(ctx, &event, sizeof(event));
    }
    return 0;
}

int trace_tcp_recvmsg(struct pt_regs *ctx, struct sock *sk, struct msghdr *msg, size_t len, int nonblock, int flags, int *addr_len) {
    u16 dport = sk->__sk_common.skc_dport;
    u16 sport = sk->__sk_common.skc_num;
    if (sport == 8000 || ntohs(dport) == 8000) {
        struct event_t event = {};
        event.pid = bpf_get_current_pid_tgid() >> 32;
        event.type = 2;
        events.perf_submit(ctx, &event, sizeof(event));
    }
    return 0;
}
"""

def run_ebpf_daemon():
    print("Starting eBPF QoS Daemon (Monitoring port 8000)...")
    b = BPF(text=bpf_text)
    b.attach_kprobe(event="tcp_sendmsg", fn_name="trace_tcp_sendmsg")
    b.attach_kprobe(event="tcp_recvmsg", fn_name="trace_tcp_recvmsg")

    dev_file = "/dev/cpu_dma_latency"
    fd = None

    def handle_event(cpu, data, size):
        nonlocal fd
        event = b["events"].event(data)
        if event.type == 1:
            # LLM wait starting: allow C6
            if fd is not None:
                os.close(fd)
                fd = None
        elif event.type == 2:
            # LLM wait ending: require low latency
            if fd is None and os.path.exists(dev_file):
                try:
                    fd = os.open(dev_file, os.O_WRONLY)
                    os.write(fd, struct.pack("i", 0))
                except Exception:
                    pass

    b["events"].open_perf_buffer(handle_event)
    print("eBPF Daemon running. Press Ctrl+C to exit.")
    try:
        while True:
            b.perf_buffer_poll()
    except KeyboardInterrupt:
        pass
    finally:
        if fd is not None:
            os.close(fd)

if __name__ == "__main__":
    if os.geteuid() != 0:
        print("ERROR: eBPF requires root privileges. Run with sudo.")
        sys.exit(1)
    run_ebpf_daemon()
