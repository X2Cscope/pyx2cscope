/*
 * Simulated X2Cscope device for compatibility tests: links an X2Cscope library version (built for
 * x86, __GENERIC_X86__) and serves LNet over TCP, so pyX2Cscope can be tested against old and new
 * firmware libraries without hardware. See build_sim.sh and tests/test_firmware_compat.py.
 *
 *   x2cscope_sim <port>
 *
 * X2Cscope_Update() runs at SIM_UPDATE_HZ (20 kHz) in simulated time, X2Cscope_Communicate() in
 * between. The test variables below change at every update; their names are used by the tests.
 *
 * SIM_API selects the interface of the library version (callback names and types):
 *   21: v2.1 (sendSerial ..., uint8_t returns)    30: v3.0 (+ flushSerial)
 *   31: v3.1 (bool returns)                       32: v3.2 and later (X2CscopeComm_*)
 * SIM_STREAMING calls X2Cscope_EnableStreaming() (library with scope streaming).
 * Build without PIE (-no-pie): the library uses 32-bit addresses, the variables must be below 4 GB.
 */
#include <errno.h>
#include <math.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include "X2CscopeComm.h"
#include "X2Cscope.h"

#ifndef SIM_API
#error define SIM_API (21, 30, 31 or 32)
#endif
#define SIM_UPDATE_HZ 20000
#define SIM_MAX_UPDATES_PER_LOOP 2000
#define SIM_COMMUNICATE_PER_LOOP 256

/* ------------------------------------------------------------------ test variables */
typedef struct {
    uint16_t a1 : 1;
    uint16_t a3 : 3;
    uint16_t rest : 12;
} SimBits;

typedef struct {
    uint16_t id;
    int32_t value;
    float gain;
} SimStruct;

volatile uint32_t simTick;          /* update ticks since start */
volatile uint16_t simCounter16;     /* simTick & 0xFFFF */
volatile int16_t simSineQ15;        /* 100 Hz sine, Q15 */
volatile float simSineF;            /* 100 Hz sine, float */
volatile uint8_t simPattern;        /* alternates 0x55 / 0x02 (SYN values) */
volatile int16_t simArray[8];       /* simArray[i] = i * 100 + (tick & 0xFF) */
volatile SimStruct simStruct = { 7u, -1234, 1.5f };
volatile SimBits simBits;
volatile uint16_t simWritable = 42u; /* written by the tests */

static void updateSignals(void)
{
    uint32_t t = ++simTick;
    simCounter16 = (uint16_t)t;
    simSineF = (float)sin(2.0 * 3.14159265358979 * 100.0 * (double)t / SIM_UPDATE_HZ);
    simSineQ15 = (int16_t)(simSineF * 32767.0f);
    simPattern = (t & 1u) ? 0x55u : 0x02u;
    for (int i = 0; i < 8; i++)
    {
        simArray[i] = (int16_t)(i * 100 + (int)(t & 0xFFu));
    }
}

/* ------------------------------------------------------------------ TCP transport */
static int client = -1;
static uint8_t rxBuf[4096];
static unsigned rxHead, rxTail;
static uint8_t txBuf[65536];
static unsigned txLen;

static void flushTx(void)
{
    unsigned sent = 0;
    while (client >= 0 && sent < txLen)
    {
        ssize_t n = send(client, txBuf + sent, txLen - sent, MSG_NOSIGNAL);
        if (n > 0) { sent += (unsigned)n; continue; }
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) { usleep(100); continue; }
        close(client);
        client = -1;
    }
    txLen = 0;
}

static void simSend(uint8_t data)
{
    if (txLen == sizeof(txBuf)) { flushTx(); }
    txBuf[txLen++] = data;
}

static uint8_t simReceive(void)
{
    return (rxTail < rxHead) ? rxBuf[rxTail++] : 0u;
}

static bool simAvailable(void)
{
    return rxTail < rxHead;
}

#if SIM_API == 21 || SIM_API == 30
void sendSerial(uint8_t data) { simSend(data); }
uint8_t receiveSerial(void) { return simReceive(); }
uint8_t isReceiveDataAvailable(void) { return simAvailable(); }
uint8_t isSendReady(void) { return 1u; }
#elif SIM_API == 31
void sendSerial(uint8_t data) { simSend(data); }
uint8_t receiveSerial(void) { return simReceive(); }
bool isReceiveDataAvailable(void) { return simAvailable(); }
bool isSendReady(void) { return true; }
#else
void X2CscopeComm_SendByte(uint8_t data) { simSend(data); }
uint8_t X2CscopeComm_ReceiveByte(void) { return simReceive(); }
bool X2CscopeComm_IsByteAvailable(void) { return simAvailable(); }
bool X2CscopeComm_IsSendReady(void) { return true; }
void X2CscopeComm_Flush(void) { flushTx(); }
#endif
#if SIM_API == 30 || SIM_API == 31
void flushSerial(void) { flushTx(); }
#endif
#if SIM_API >= 30
void X2CscopeComm_PostInit(void) { }
#endif

static int listenOn(int port)
{
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    int one = 1;
    struct sockaddr_in addr;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons((uint16_t)port);
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0 || listen(fd, 1) != 0)
    {
        perror("listen");
        exit(2);
    }
    return fd;
}

static void readClient(void)
{
    if (rxTail == rxHead) { rxTail = rxHead = 0; }
    if (rxHead == sizeof(rxBuf)) { return; }
    ssize_t n = recv(client, rxBuf + rxHead, sizeof(rxBuf) - rxHead, MSG_DONTWAIT);
    if (n > 0)
    {
        rxHead += (unsigned)n;
    }
    else if (n == 0 || (errno != EAGAIN && errno != EWOULDBLOCK))
    {
        close(client);
        client = -1;
#ifdef SIM_STREAMING
        X2Cscope_HostDisconnected();
#endif
    }
}

static double nowSeconds(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + ts.tv_nsec * 1e-9;
}

int main(int argc, char **argv)
{
    int port = (argc > 1) ? atoi(argv[1]) : 12666;
    int server = listenOn(port);
    double start, done = 0.0;

    signal(SIGPIPE, SIG_IGN);
    X2Cscope_Init();
#ifdef SIM_STREAMING
    X2Cscope_EnableStreaming();
#endif
    printf("x2cscope_sim API %d listening on %d\n", SIM_API, port);
    fflush(stdout);
    start = nowSeconds();

    for (;;)
    {
        struct pollfd fds[1];
        if (client < 0)
        {
            fds[0].fd = server;
            fds[0].events = POLLIN;
            if (poll(fds, 1, 1) > 0)
            {
                int one = 1;
                client = accept(server, NULL, NULL);
                setsockopt(client, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
                rxHead = rxTail = 0;
                txLen = 0;
            }
        }
        else
        {
            fds[0].fd = client;
            fds[0].events = POLLIN;
            if (poll(fds, 1, 0) > 0) { readClient(); }
        }

        /* updates due in simulated time (catch up at most SIM_MAX_UPDATES_PER_LOOP) */
        double due = (nowSeconds() - start) * SIM_UPDATE_HZ;
        int count = 0;
        while (done < due && count < SIM_MAX_UPDATES_PER_LOOP)
        {
            updateSignals();
            X2Cscope_Update();
            done += 1.0;
            count++;
        }
        if (done < due) { done = due; }          /* too slow: skip, as a late interrupt would */

        for (int i = 0; i < SIM_COMMUNICATE_PER_LOOP; i++)
        {
            X2Cscope_Communicate();
        }
        flushTx();
        usleep(100);
    }
}
