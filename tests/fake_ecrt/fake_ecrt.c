/*
 * Minimal stand-in for libethercat (IgH EtherCAT master userspace library),
 * used only by the test suite to run generated programs without hardware.
 *
 * It lays out the process image like the real master (per slave: output
 * sync managers, then inputs), simulates slaves that reach OP after a short
 * start-up, and can simulate a cable unplug with the environment variable
 *
 *   FAKE_ECAT_DROP=<first cycle>:<last cycle>   link down for these cycles
 *
 * Input entries are filled with values derived from the cycle counter.
 * Build against the real ecrt.h so the ABI matches.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "ecrt.h"

/* Several functions return void in 1.5 and int in 1.6. */
#if ECRT_VER_MAJOR > 1 || (ECRT_VER_MAJOR == 1 && ECRT_VER_MINOR >= 6)
#define VOID_OR_INT int
#define RETURN_OK return 0
#else
#define VOID_OR_INT void
#define RETURN_OK return
#endif

#define MAX_SC   16
#define MAX_REGS 512
#define BOOT_CYCLES 100        /* cycles from link-up until the slaves are in OP */

struct ec_slave_config {
    uint16_t alias, pos;
    uint32_t vid, pcode;
    const ec_sync_info_t *syncs;
    unsigned int base;          /* byte offset of this slave in the domain */
    unsigned int size;          /* bytes */
};

typedef struct {
    unsigned int byte, bit, bits;
    int input;
} fake_reg_t;

struct ec_domain {
    uint8_t *data;
    size_t size;
    fake_reg_t regs[MAX_REGS];
    unsigned int nregs;
};

struct ec_master {
    struct ec_slave_config sc[MAX_SC];
    unsigned int nsc;
    struct ec_domain domain;
    int activated;
    uint64_t cycle;
    uint64_t drop_from, drop_to;
    uint64_t up_since;          /* cycle when the link came (back) up */
    int link_up;
};

static struct ec_master the_master;

ec_master_t *ecrt_request_master(unsigned int index)
{
    const char *drop = getenv("FAKE_ECAT_DROP");
    if (index != 0 || getenv("FAKE_ECAT_NO_MASTER"))
        return NULL;
    memset(&the_master, 0, sizeof(the_master));
    the_master.drop_from = the_master.drop_to = UINT64_MAX;
    if (drop) {
        unsigned long long a, b;
        if (sscanf(drop, "%llu:%llu", &a, &b) == 2) {
            the_master.drop_from = a;
            the_master.drop_to = b;
        }
    }
    fprintf(stderr, "[FAKE] master requested\n");
    return &the_master;
}

void ecrt_release_master(ec_master_t *m)
{
    free(m->domain.data);
    m->domain.data = NULL;
    fprintf(stderr, "[FAKE] master released after %llu cycles\n", (unsigned long long)m->cycle);
}

ec_domain_t *ecrt_master_create_domain(ec_master_t *m) { return &m->domain; }

ec_slave_config_t *ecrt_master_slave_config(ec_master_t *m, uint16_t alias, uint16_t pos,
                                            uint32_t vid, uint32_t pcode)
{
    if (m->nsc >= MAX_SC) return NULL;
    struct ec_slave_config *sc = &m->sc[m->nsc++];
    memset(sc, 0, sizeof(*sc));
    sc->alias = alias; sc->pos = pos; sc->vid = vid; sc->pcode = pcode;
    return sc;
}

int ecrt_slave_config_pdos(ec_slave_config_t *sc, unsigned int n_syncs, const ec_sync_info_t syncs[])
{
    (void)n_syncs;
    for (const ec_sync_info_t *s = syncs; s->index != 0xff; ++s) {
        if (s->index >= EC_MAX_SYNC_MANAGERS) return -1;
        for (unsigned int p = 0; p < s->n_pdos; ++p)
            if (!s->pdos[p].entries && s->pdos[p].n_entries) return -1;
    }
    sc->syncs = syncs;
    return 0;
}

VOID_OR_INT ecrt_slave_config_dc(ec_slave_config_t *sc, uint16_t assign, uint32_t c0, int32_t s0,
                         uint32_t c1, int32_t s1)
{
    (void)sc; (void)c1; (void)s1;
    fprintf(stderr, "[FAKE] DC assign 0x%04X sync0 %u ns shift %d ns\n", assign, c0, s0);
    RETURN_OK;
}

int ecrt_master_select_reference_clock(ec_master_t *m, ec_slave_config_t *sc)
{
    (void)m;
    return sc ? 0 : -1;
}

/* Bit length of one sync manager direction for a slave, and the position of an entry. */
static int locate(const struct ec_slave_config *sc, uint16_t idx, uint8_t sub,
                  unsigned int *bitpos, unsigned int *bits, int *input, unsigned int *total_bits)
{
    unsigned int pos = 0;
    int found = 0;
    for (int pass = 0; pass < 2; ++pass) {              /* outputs first, then inputs */
        ec_direction_t want = pass == 0 ? EC_DIR_OUTPUT : EC_DIR_INPUT;
        for (const ec_sync_info_t *s = sc->syncs; s && s->index != 0xff; ++s) {
            if (s->dir != want) continue;
            for (unsigned int p = 0; p < s->n_pdos; ++p)
                for (unsigned int e = 0; e < s->pdos[p].n_entries; ++e) {
                    const ec_pdo_entry_info_t *en = &s->pdos[p].entries[e];
                    if (!found && en->index == idx && en->subindex == sub && idx) {
                        *bitpos = pos; *bits = en->bit_length; *input = pass == 1; found = 1;
                    }
                    pos += en->bit_length;
                }
            pos = (pos + 7) & ~7u;                         /* each SM starts on a byte */
        }
    }
    *total_bits = pos;
    return found ? 0 : -1;
}

int ecrt_domain_reg_pdo_entry_list(ec_domain_t *d, const ec_pdo_entry_reg_t *regs)
{
    ec_master_t *m = &the_master;
    unsigned int base = 0;
    for (unsigned int i = 0; i < m->nsc; ++i) {           /* lay out slaves */
        unsigned int bp, b, total; int in;
        locate(&m->sc[i], 0xffff, 0xff, &bp, &b, &in, &total);
        m->sc[i].base = base;
        m->sc[i].size = total / 8;
        base += total / 8;
    }
    d->size = base;
    for (const ec_pdo_entry_reg_t *r = regs; r->index; ++r) {
        struct ec_slave_config *sc = NULL;
        for (unsigned int i = 0; i < m->nsc; ++i)
            if (m->sc[i].alias == r->alias && m->sc[i].pos == r->position &&
                m->sc[i].vid == r->vendor_id && m->sc[i].pcode == r->product_code)
                sc = &m->sc[i];
        if (!sc) {
            fprintf(stderr, "[FAKE] reg 0x%04X:%02X: no slave config %u:%u\n", r->index, r->subindex,
                    r->alias, r->position);
            return -1;
        }
        unsigned int bp, bits, total; int input;
        if (locate(sc, r->index, r->subindex, &bp, &bits, &input, &total)) {
            fprintf(stderr, "[FAKE] reg 0x%04X:%02X not mapped\n", r->index, r->subindex);
            return -1;
        }
        if (bp % 8 && !r->bit_position) {
            fprintf(stderr, "[FAKE] reg 0x%04X:%02X is not byte aligned and has no bit_position\n",
                    r->index, r->subindex);
            return -1;
        }
        *r->offset = sc->base + bp / 8;
        if (r->bit_position) *r->bit_position = bp % 8;
        if (d->nregs < MAX_REGS)
            d->regs[d->nregs++] = (fake_reg_t){sc->base + bp / 8, bp % 8, bits, input};
    }
    return 0;
}

VOID_OR_INT ecrt_master_application_time(ec_master_t *m, uint64_t t) { (void)m; (void)t; RETURN_OK; }
VOID_OR_INT ecrt_master_sync_reference_clock(ec_master_t *m) { (void)m; RETURN_OK; }
VOID_OR_INT ecrt_master_sync_slave_clocks(ec_master_t *m) { (void)m; RETURN_OK; }

int ecrt_master_activate(ec_master_t *m)
{
    m->domain.data = calloc(1, m->domain.size ? m->domain.size : 1);
    m->activated = 1;
    return m->domain.data ? 0 : -1;
}

#if ECRT_VER_MAJOR > 1 || (ECRT_VER_MAJOR == 1 && ECRT_VER_MINOR >= 6)
uint8_t *ecrt_domain_data(const ec_domain_t *d) { return d->data; }
#else
uint8_t *ecrt_domain_data(ec_domain_t *d) { return d->data; }
#endif
size_t ecrt_domain_size(const ec_domain_t *d) { return d->size; }

static int in_op(const ec_master_t *m)
{
    return m->link_up && m->cycle - m->up_since >= BOOT_CYCLES;
}

VOID_OR_INT ecrt_master_receive(ec_master_t *m)
{
    m->cycle++;
    int up = !(m->cycle >= m->drop_from && m->cycle <= m->drop_to);
    if (up && !m->link_up) m->up_since = m->cycle;
    m->link_up = up;
    RETURN_OK;
}

VOID_OR_INT ecrt_domain_process(ec_domain_t *d)
{
    ec_master_t *m = &the_master;
    if (!in_op(m)) RETURN_OK;
    for (unsigned int i = 0; i < d->nregs; ++i) {      /* slaves answer with fresh inputs */
        fake_reg_t *r = &d->regs[i];
        if (!r->input) continue;
        if (r->bits == 1) {
            if ((m->cycle / 100 + i) & 1) d->data[r->byte] |= 1u << r->bit;
            else d->data[r->byte] &= ~(1u << r->bit);
        } else {
            uint64_t v = m->cycle + i;
            for (unsigned int b = 0; b < r->bits / 8; ++b)
                d->data[r->byte + b] = (uint8_t)(v >> (8 * b));
        }
    }
    RETURN_OK;
}

VOID_OR_INT ecrt_domain_queue(ec_domain_t *d) { (void)d; RETURN_OK; }
#if ECRT_VER_MAJOR > 1 || (ECRT_VER_MAJOR == 1 && ECRT_VER_MINOR >= 6)
int ecrt_master_send(ec_master_t *m) { (void)m; return 0; }
#else
size_t ecrt_master_send(ec_master_t *m) { (void)m; return 0; }
#endif

VOID_OR_INT ecrt_master_state(const ec_master_t *m, ec_master_state_t *s)
{
    memset(s, 0, sizeof(*s));
    s->link_up = m->link_up;
    s->slaves_responding = m->link_up ? m->nsc : 0;
    s->al_states = !m->link_up ? 0 : in_op(m) ? 0x08 : 0x02;
    RETURN_OK;
}

VOID_OR_INT ecrt_domain_state(const ec_domain_t *d, ec_domain_state_t *s)
{
    const ec_master_t *m = &the_master;
    memset(s, 0, sizeof(*s));
    if (!m->link_up) {
        s->wc_state = EC_WC_ZERO;
    } else if (in_op(m)) {
        s->working_counter = 3 * m->nsc;
        s->wc_state = EC_WC_COMPLETE;
    } else {
        s->working_counter = 0;
        s->wc_state = EC_WC_ZERO;
    }
    (void)d;
    RETURN_OK;
}

int ecrt_master_sdo_upload(ec_master_t *m, uint16_t pos, uint16_t idx, uint8_t sub,
                           uint8_t *target, size_t size, size_t *result_size, uint32_t *abort_code)
{
    (void)m; (void)pos; (void)idx; (void)sub;
    memset(target, 0, size);
    *result_size = size;
    *abort_code = 0;
    return 0;
}

int ecrt_master_sdo_download(ec_master_t *m, uint16_t pos, uint16_t idx, uint8_t sub,
                             const uint8_t *data, size_t size, uint32_t *abort_code)
{
    (void)m; (void)pos; (void)idx; (void)sub; (void)data; (void)size;
    *abort_code = 0;
    return 0;
}

float ecrt_read_real(const void *data) { float f; memcpy(&f, data, 4); return f; }
double ecrt_read_lreal(const void *data) { double f; memcpy(&f, data, 8); return f; }
void ecrt_write_real(void *data, float v) { memcpy(data, &v, 4); }
void ecrt_write_lreal(void *data, double v) { memcpy(data, &v, 8); }
