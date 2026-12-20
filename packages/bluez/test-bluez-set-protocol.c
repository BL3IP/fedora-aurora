#undef NDEBUG
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#include <glib.h>

/* Include the real patched BlueZ profiles/input/device.c directly so we test
 * the exact static functions, struct layout, and state transitions! */
#include "profiles/input/device.c"

/* --- Mock state --- */
struct mock_state {
	unsigned int input_count;
	uint8_t keys[2];
	uint16_t vendor;
	uint16_t product;
	uint16_t version;
	bool bonded;
	bool cable_pairing;
	bool uhid_created;
	int uhid_create_calls;
	int uhid_replay_calls;
	int uhid_destroy_calls;
	int set_report_reply_calls;
	int get_report_reply_calls;
	uint8_t last_reply_status;
	uint32_t last_reply_id;
	int service_connect_calls;
	int service_disconnect_calls;
	unsigned int next_timer_id;
	unsigned int active_timer_id;
	timeout_func_t active_timer_cb;
	void *active_timer_data;
	int timer_add_calls;
	int timer_remove_calls;
};

static struct mock_state M;

static void reset_mock(uint16_t vendor, uint16_t product)
{
	memset(&M, 0, sizeof(M));
	M.vendor = vendor;
	M.product = product;
	M.version = 0x0100;
	M.bonded = true;
	M.next_timer_id = 1;
}

/* --- Minimal BlueZ symbol stubs --- */
void btd_debug(uint16_t index, const char *format, ...) { (void)index; (void)format; }
void btd_error(uint16_t index, const char *format, ...) { (void)index; (void)format; }
void btd_warn(uint16_t index, const char *format, ...) { (void)index; (void)format; }
void btd_info(uint16_t index, const char *format, ...) { (void)index; (void)format; }
void btd_log(uint16_t index, int priority, const char *format, ...) { (void)index; (void)priority; (void)format; }
void __btd_log_init(const char *debug, int detach) { (void)debug; (void)detach; }

int ba2str(const bdaddr_t *ba, char *str) { (void)ba; strcpy(str, "AA:BB:CC:DD:EE:FF"); return 17; }
int str2ba(const char *str, bdaddr_t *ba) { (void)str; memset(ba, 0, sizeof(*ba)); return 0; }

unsigned int timeout_add_seconds(unsigned int timeout, timeout_func_t func,
				 void *user_data, timeout_destroy_func_t destroy)
{
	(void)timeout; (void)destroy;
	M.timer_add_calls++;
	M.active_timer_id = M.next_timer_id++;
	M.active_timer_cb = func;
	M.active_timer_data = user_data;
	return M.active_timer_id;
}
void timeout_remove(unsigned int id)
{
	M.timer_remove_calls++;
	if (id && id == M.active_timer_id) {
		M.active_timer_id = 0;
		M.active_timer_cb = NULL;
		M.active_timer_data = NULL;
	}
}

struct bt_uhid *bt_uhid_new_default(void) { return calloc(1, 8); }
struct bt_uhid *bt_uhid_ref(struct bt_uhid *u) { return u; }
void bt_uhid_unref(struct bt_uhid *u) { free(u); }
bool bt_uhid_created(struct bt_uhid *u) { (void)u; return M.uhid_created; }
int bt_uhid_create(struct bt_uhid *u, const char *name, bdaddr_t *src, bdaddr_t *dst,
		   uint32_t vendor, uint32_t product, uint32_t version, uint32_t country,
		   uint8_t type, void *rd_data, size_t rd_size)
{
	(void)u; (void)name; (void)src; (void)dst; (void)vendor; (void)product;
	(void)version; (void)country; (void)type; (void)rd_data; (void)rd_size;
	M.uhid_create_calls++;
	M.uhid_created = true;
	return 0;
}
int bt_uhid_replay(struct bt_uhid *u) { (void)u; M.uhid_replay_calls++; return 0; }
int bt_uhid_destroy(struct bt_uhid *u, bool force)
{
	(void)u;
	M.uhid_destroy_calls++;
	if (force || uhid_state != UHID_PERSIST)
		M.uhid_created = false;
	return 0;
}
unsigned int bt_uhid_register(struct bt_uhid *u, uint32_t event, bt_uhid_callback_t func, void *user_data)
{ (void)u; (void)event; (void)func; (void)user_data; return 1; }
bool bt_uhid_unregister_all(struct bt_uhid *u) { (void)u; return true; }
int bt_uhid_input(struct bt_uhid *u, uint8_t number, const void *data, size_t size)
{
	const uint8_t *report = data;

	assert(u && M.uhid_created && number == 0);
	assert(size == 9 && report[0] == 1);
	assert(M.input_count < G_N_ELEMENTS(M.keys));
	M.keys[M.input_count++] = report[3];
	return 0;
}
int bt_uhid_set_report_reply(struct bt_uhid *u, uint32_t id, uint8_t status)
{ (void)u; M.last_reply_id = id; M.last_reply_status = status; M.set_report_reply_calls++; return 0; }
int bt_uhid_get_report_reply(struct bt_uhid *u, uint32_t id, uint8_t number, uint8_t status, const void *data, size_t size)
{ (void)u; M.last_reply_id = id; (void)number; (void)data; (void)size; M.last_reply_status = status; M.get_report_reply_calls++; return 0; }

struct btd_service *btd_service_ref(struct btd_service *s) { return s; }
void btd_service_unref(struct btd_service *s) { (void)s; }
struct btd_device *btd_service_get_device(const struct btd_service *s) { (void)s; return NULL; }
btd_service_state_t btd_service_get_state(const struct btd_service *s) { (void)s; return BTD_SERVICE_STATE_CONNECTED; }
void btd_service_connecting_complete(struct btd_service *s, int err) { (void)s; (void)err; M.service_connect_calls++; }
void btd_service_disconnecting_complete(struct btd_service *s, int err) { (void)s; (void)err; M.service_disconnect_calls++; }
void btd_service_set_user_data(struct btd_service *s, void *d) { (void)s; (void)d; }
void *btd_service_get_user_data(const struct btd_service *s) { (void)s; return NULL; }
int btd_service_connect(struct btd_service *s) { (void)s; return 0; }

struct btd_device *btd_device_ref(struct btd_device *d) { return d; }
void btd_device_unref(struct btd_device *d) { (void)d; }
bool device_is_bonded(struct btd_device *d, uint8_t t) { (void)d; (void)t; return M.bonded; }
bool device_is_cable_pairing(struct btd_device *d) { (void)d; return M.cable_pairing; }
void device_remove_bonding(struct btd_device *d, uint8_t t) { (void)d; (void)t; }
uint16_t btd_device_get_vendor(struct btd_device *d) { (void)d; return M.vendor; }
uint16_t btd_device_get_product(struct btd_device *d) { (void)d; return M.product; }
uint16_t btd_device_get_version(struct btd_device *d) { (void)d; return M.version; }
bool device_name_known(struct btd_device *d) { (void)d; return true; }
void device_get_name(struct btd_device *d, char *name, size_t len) { (void)d; snprintf(name, len, "Magic Keyboard"); }
const char *device_get_path(const struct btd_device *d) { (void)d; return "/org/bluez/hci0/dev_AA"; }
struct btd_adapter *device_get_adapter(struct btd_device *d) { (void)d; return NULL; }
const bdaddr_t *device_get_address(struct btd_device *d) { (void)d; static bdaddr_t b; return &b; }
const bdaddr_t *btd_adapter_get_address(struct btd_adapter *a) { (void)a; static bdaddr_t b; return &b; }
const sdp_record_t *btd_device_get_record(struct btd_device *d, const char *u) { (void)d; (void)u; return NULL; }
void device_set_refresh_discovery(struct btd_device *d, bool r) { (void)d; (void)r; }
void btd_device_set_trusted(struct btd_device *d, gboolean t) { (void)d; (void)t; }
void device_set_wake_support(struct btd_device *d, bool w) { (void)d; (void)w; }
void device_set_wake_override(struct btd_device *d, bool w) { (void)d; (void)w; }
bool device_get_wake_allowed(struct btd_device *d) { (void)d; return false; }
int btd_device_connect_services(struct btd_device *d, GSList *s) { (void)d; (void)s; return 0; }
struct btd_profile *btd_service_get_profile(const struct btd_service *s) { (void)s; return NULL; }
int btd_profile_register(struct btd_profile *p) { (void)p; return 0; }
void btd_profile_unregister(struct btd_profile *p) { (void)p; }
DBusConnection *btd_get_dbus_connection(void) { return NULL; }
gboolean g_dbus_register_interface(DBusConnection *c, const char *p, const char *n, const GDBusMethodTable *m, const GDBusSignalTable *s, const GDBusPropertyTable *pr, void *u, GDBusDestroyFunction d) { (void)c;(void)p;(void)n;(void)m;(void)s;(void)pr;(void)u;(void)d; return TRUE; }
gboolean g_dbus_unregister_interface(DBusConnection *c, const char *p, const char *n) { (void)c;(void)p;(void)n; return TRUE; }
void g_dbus_emit_property_changed(DBusConnection *c, const char *p, const char *i, const char *n) { (void)c;(void)p;(void)i;(void)n; }
sdp_data_t *sdp_data_get(const sdp_record_t *rec, uint16_t attr_id) { (void)rec; (void)attr_id; return NULL; }
void bt_clear_cached_session(const bdaddr_t *src, const bdaddr_t *dst) { (void)src; (void)dst; }
gboolean bt_io_set(GIOChannel *io, GError **err, BtIOOption opt1, ...) { (void)io; (void)err; (void)opt1; return TRUE; }
GIOChannel *bt_io_connect(BtIOConnect connect, gpointer user_data, GDestroyNotify destroy, GError **err, BtIOOption opt1, ...) { (void)connect;(void)user_data;(void)destroy;(void)err;(void)opt1; return NULL; }
void queue_foreach(struct queue *q, queue_foreach_func_t f, void *d) { (void)q; (void)f; (void)d; }
void queue_destroy(struct queue *q, queue_destroy_func_t d) { (void)q; (void)d; }
struct queue *queue_new(void) { return NULL; }
bool queue_push_tail(struct queue *q, void *d) { (void)q; (void)d; return true; }
bool queue_remove(struct queue *q, void *d) { (void)q; (void)d; return true; }
gboolean device_is_temporary(struct btd_device *device) { (void)device; return FALSE; }
const char *btd_device_get_icon(struct btd_device *device) { (void)device; return "input-keyboard"; }
int server_set_cable_pairing(const bdaddr_t *src, bool device_cable_pairing) { (void)src; (void)device_cable_pairing; return 0; }
struct btd_adapter *adapter_find(const bdaddr_t *sba) { (void)sba; return NULL; }
struct btd_device *btd_adapter_find_device(struct btd_adapter *adapter, const bdaddr_t *dst, uint8_t bdaddr_type) { (void)adapter; (void)dst; (void)bdaddr_type; return NULL; }
struct btd_service *btd_device_get_service(struct btd_device *dev, const char *uuid) { (void)dev; (void)uuid; return NULL; }
bool btd_device_is_connected(struct btd_device *dev) { (void)dev; return true; }
int sdp_get_string_attr(const sdp_record_t *rec, uint16_t attrid, char *value, size_t valuelen) { (void)rec; (void)attrid; (void)value; (void)valuelen; return -1; }

static struct hidp_connadd_req *make_req(uint16_t vendor, uint16_t product)
{
	struct hidp_connadd_req *req = g_new0(struct hidp_connadd_req, 1);
	req->vendor = vendor;
	req->product = product;
	req->version = 0x0100;
	req->rd_size = 4;
	req->rd_data = g_malloc0(4);
	return req;
}

static void open_test_channels(struct input_device *idev, int *peer_ctrl_fd,
							int *peer_intr_fd)
{
	int cfd[2], ifd[2];
	assert(socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK, 0, cfd) == 0);
	assert(socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK, 0, ifd) == 0);
	idev->ctrl_io = g_io_channel_unix_new(cfd[0]);
	g_io_channel_set_close_on_unref(idev->ctrl_io, TRUE);
	idev->intr_io = g_io_channel_unix_new(ifd[0]);
	g_io_channel_set_close_on_unref(idev->intr_io, TRUE);
	*peer_ctrl_fd = cfd[1];
	*peer_intr_fd = ifd[1];
}

static struct input_device *make_idev(int *peer_ctrl_fd, int *peer_intr_fd)
{
	struct input_device *idev = g_new0(struct input_device, 1);
	idev->device = (struct btd_device *)&M;
	idev->type = BT_UHID_KEYBOARD;
	idev->uhid = bt_uhid_new_default();
	open_test_channels(idev, peer_ctrl_fd, peer_intr_fd);
	return idev;
}

static void cleanup_idev(struct input_device *idev, int pctrl, int pintr)
{
	close(pctrl);
	close(pintr);
	input_device_free(idev);
}

/* Run the actual GLib watches with local packet sockets. Count reports
 * entering bt_uhid_input(), including the release for each press. */
static void dispatch_input(void)
{
	unsigned int n = 0;

	while (g_main_context_iteration(NULL, FALSE))
		assert(++n < 16);
}

static void send_key_report(int intr, bool pressed)
{
	uint8_t packet[10] = { HIDP_TRANS_DATA | HIDP_DATA_RTYPE_INPUT, 1 };

	packet[4] = pressed ? 4 : 0;
	assert(write(intr, packet, sizeof(packet)) == sizeof(packet));
	dispatch_input();
}

static void input_cycle(struct input_device *idev, int ctrl, int intr,
				int outcome, int order, bool target)
{
	const GIOCondition cond = G_IO_IN | G_IO_HUP | G_IO_ERR | G_IO_NVAL;
	uint8_t buf[4], ack = outcome ? HIDP_HSHK_ERR_UNSUPPORTED_REQUEST :
							HIDP_HSHK_SUCCESSFUL;
	ssize_t n;

	M.input_count = 0;
	idev->req = make_req(M.vendor, M.product);
	idev->sec_watch = g_io_add_watch(idev->intr_io, G_IO_OUT,
							encrypt_notify, idev);
	idev->intr_watch = g_io_add_watch(idev->intr_io, cond,
							intr_watch_cb, idev);
	idev->ctrl_watch = g_io_add_watch(idev->ctrl_io, cond,
							ctrl_watch_cb, idev);
	dispatch_input();
	n = read(ctrl, buf, sizeof(buf));
	if (target) {
		assert(n == 1 && buf[0] == 0x71);
		assert(!M.uhid_created && M.active_timer_cb);
	} else {
		assert(n < 0 && errno == EAGAIN);
		assert(M.uhid_created);
	}

	/* Press and release before the reply, across it, or both after it. */
	if (order != 2)
		send_key_report(intr, true);
	if (order == 0)
		send_key_report(intr, false);

	if (outcome == 3) {
		/* Disconnect with zero, one or both reports still pending. */
		assert(target && !M.input_count);
		goto disconnect;
	}

	if (target) {
		assert(!M.input_count);
		if (outcome == 2) {
			/* A one-shot timer is removed when its callback returns. */
			assert(!M.active_timer_cb(M.active_timer_data));
			M.active_timer_id = 0;
			M.active_timer_cb = NULL;
			M.active_timer_data = NULL;
		} else
			assert(write(ctrl, &ack, 1) == 1);
		dispatch_input();
	}
	assert(M.uhid_created);
	if (order == 2)
		send_key_report(intr, true);
	if (order != 0)
		send_key_report(intr, false);

	assert(M.input_count == 2);
	assert(M.keys[0] == 4 && M.keys[1] == 0);

disconnect:
	close(intr);
	dispatch_input();
	close(ctrl);
	dispatch_input();
	assert(!idev->intr_io && !idev->ctrl_io);
	assert(!idev->intr_watch && !idev->ctrl_watch);
	assert(!idev->req && !idev->report_req_pending && !M.active_timer_cb);
	assert(!M.uhid_created);
	if (outcome == 3)
		assert(!M.input_count);
}

static void test_early_input(void)
{
	const uint16_t products[] = {
		0x029a, 0x029f, 0x0321, 0x0322, 0x029c, 0x0320,
	};
	unsigned int passed = 0, controls = 0, cancelled = 0;

	uhid_state = UHID_ENABLED;
	for (size_t i = 0; i < G_N_ELEMENTS(products); i++) {
		bool target = i < 4;
		for (int outcome = 0; outcome < (target ? 4 : 1); outcome++) {
			for (int order = 0; order < 3; order++) {
				int ctrl, intr;
				struct input_device *idev;

				reset_mock(0x004c, products[i]);
				idev = make_idev(&ctrl, &intr);
				input_cycle(idev, ctrl, intr, outcome, order, target);

				/* Keep the profile and UHID object, replace both sockets. */
				open_test_channels(idev, &ctrl, &intr);
				input_cycle(idev, ctrl, intr, outcome == 3 ? 0 : outcome,
								order, target);
				assert(M.uhid_create_calls == (outcome == 3 ? 1 : 2));
				if (outcome == 3)
					cancelled++;
				else if (target)
					passed++;
				else
					controls++;
				input_device_free(idev);
			}
		}
	}
	printf("PASS early input: %u fresh/reconnect pairs, %u controls, "
		"%u cancelled then reconnected\n", passed, controls, cancelled);
}

/* Disconnect during a feature request. Reuse the profile across real
 * socket hangups and check the new link starts with its own 0x71. */
static void test_interrupted_report(uint16_t vendor, uint16_t product,
				bool set, bool intr_first)
{
	int ctrl, intr;
	uint8_t data[4], ack = HIDP_HSHK_SUCCESSFUL;
	struct uhid_event ev = { 0 };
	struct input_device *idev;

	reset_mock(vendor, product);
	idev = make_idev(&ctrl, &intr);
	idev->req = make_req(M.vendor, M.product);
	encrypt_notify(idev->intr_io, G_IO_OUT, idev);
	assert(read(ctrl, data, sizeof(data)) == 1 && data[0] == 0x71);
	assert(write(ctrl, &ack, 1) == 1);
	assert(hidp_recv_ctrl_message(idev->ctrl_io, idev));
	assert(M.uhid_created);

	if (set) {
		ev.u.set_report.id = 42;
		ev.u.set_report.rtype = UHID_FEATURE_REPORT;
		ev.u.set_report.size = 1;
		ev.u.set_report.data[0] = 0x50;
		hidp_send_set_report(&ev, idev);
	} else {
		ev.u.get_report.id = 42;
		ev.u.get_report.rtype = UHID_FEATURE_REPORT;
		ev.u.get_report.rnum = 0x50;
		hidp_send_get_report(&ev, idev);
	}
	assert(read(ctrl, data, sizeof(data)) == 2 && data[1] == 0x50);
	assert(M.active_timer_cb && idev->report_rsp_id == 42);

	idev->intr_watch = g_io_add_watch(idev->intr_io, G_IO_HUP |
			G_IO_ERR | G_IO_NVAL, intr_watch_cb, idev);
	idev->ctrl_watch = g_io_add_watch(idev->ctrl_io, G_IO_HUP |
			G_IO_ERR | G_IO_NVAL, ctrl_watch_cb, idev);
	close(intr_first ? intr : ctrl);
	dispatch_input();
	close(intr_first ? ctrl : intr);
	dispatch_input();
	assert(!idev->ctrl_io && !idev->intr_io);
	assert(!idev->report_req_pending && !idev->report_req_timer);
	assert(!idev->report_rsp_id && !M.active_timer_cb);
	assert(!M.uhid_created && M.uhid_destroy_calls == 1);
	assert(M.set_report_reply_calls == set);
	assert(M.get_report_reply_calls == !set);
	assert(M.last_reply_id == 42 && M.last_reply_status == EIO);

	open_test_channels(idev, &ctrl, &intr);
	input_cycle(idev, ctrl, intr, 0, 0, true);
	assert(M.uhid_create_calls == 2 && !M.uhid_replay_calls);
	input_device_free(idev);
}

int main(void)
{
	uint8_t buf[16];
	ssize_t n;

	/* 1. Unaffected keyboards: no SET_PROTOCOL sent, immediate UHID create */
	uint16_t unaffected[][2] = {
		{0x046d, 0xb369},
		{0x004c, 0x029c}, /* Magic Keyboard without Touch ID */
		{0x05ac, 0x0267},
	};
	for (size_t i = 0; i < sizeof(unaffected) / sizeof(unaffected[0]); i++) {
		int pctrl, pintr;
		reset_mock(unaffected[i][0], unaffected[i][1]);
		struct input_device *idev = make_idev(&pctrl, &pintr);
		idev->req = make_req(unaffected[i][0], unaffected[i][1]);
		assert(encrypt_notify(idev->intr_io, G_IO_OUT, idev) == FALSE);
		assert(M.uhid_create_calls == 1);
		assert(idev->report_req_pending == 0);
		assert(idev->req == NULL);
		n = read(pctrl, buf, sizeof(buf));
		assert(n < 0 && errno == EAGAIN);
		cleanup_idev(idev, pctrl, pintr);
	}
	printf("PASS 1: unaffected keyboards send 0 ctrl bytes and create UHID immediately\n");

	/* 2. All 4 affected Touch ID PIDs (both 0x004c and 0x05ac) — ACK success */
	uint16_t affected[][2] = {
		{0x004c, 0x029a}, {0x004c, 0x029f}, {0x004c, 0x0321}, {0x004c, 0x0322},
		{0x05ac, 0x029a}, {0x05ac, 0x029f}, {0x05ac, 0x0321}, {0x05ac, 0x0322},
	};
	for (size_t i = 0; i < sizeof(affected) / sizeof(affected[0]); i++) {
		int pctrl, pintr;
		reset_mock(affected[i][0], affected[i][1]);
		struct input_device *idev = make_idev(&pctrl, &pintr);
		idev->req = make_req(affected[i][0], affected[i][1]);
		assert(encrypt_notify(idev->intr_io, G_IO_OUT, idev) == FALSE);
		/* UHID must NOT be created yet! */
		assert(M.uhid_create_calls == 0);
		assert(idev->report_req_pending == (HIDP_TRANS_SET_PROTOCOL | HIDP_PROTO_REPORT));
		assert(M.active_timer_id != 0);
		/* Verify exact 1-byte SET_PROTOCOL(Report) = 0x71 on wire */
		n = read(pctrl, buf, sizeof(buf));
		assert(n == 1 && buf[0] == (HIDP_TRANS_SET_PROTOCOL | HIDP_PROTO_REPORT));
		/* Send HIDP_HSHK_SUCCESSFUL = 0x00 */
		uint8_t ack = HIDP_TRANS_HANDSHAKE | HIDP_HSHK_SUCCESSFUL;
		assert(write(pctrl, &ack, 1) == 1);
		assert(hidp_recv_ctrl_message(idev->ctrl_io, idev) == true);
		/* Now UHID MUST be created, timer removed, no spurious set_report_reply! */
		assert(M.uhid_create_calls == 1);
		assert(M.set_report_reply_calls == 0);
		assert(idev->report_req_pending == 0);
		assert(idev->req == NULL);
		assert(M.active_timer_id == 0);
		cleanup_idev(idev, pctrl, pintr);
	}
	printf("PASS 2: all 8 vendor/PID Touch ID pairs send 0x71 before UHID create and complete on ACK\n");

	/* 3. Negative handshake (UNSUPPORTED_REQUEST & ERR_FATAL) -> UHID still created */
	uint8_t errs[] = {HIDP_HSHK_ERR_UNSUPPORTED_REQUEST, HIDP_HSHK_NOT_READY, HIDP_HSHK_ERR_FATAL};
	for (size_t i = 0; i < sizeof(errs); i++) {
		int pctrl, pintr;
		reset_mock(0x004c, 0x029f);
		struct input_device *idev = make_idev(&pctrl, &pintr);
		idev->req = make_req(0x004c, 0x029f);
		encrypt_notify(idev->intr_io, G_IO_OUT, idev);
		assert(M.uhid_create_calls == 0);
		n = read(pctrl, buf, sizeof(buf));
		assert(n == 1 && buf[0] == 0x71);
		uint8_t hshk = HIDP_TRANS_HANDSHAKE | errs[i];
		assert(write(pctrl, &hshk, 1) == 1);
		assert(hidp_recv_ctrl_message(idev->ctrl_io, idev) == true);
		assert(M.uhid_create_calls == 1);
		assert(M.set_report_reply_calls == 0);
		assert(idev->report_req_pending == 0);
		assert(idev->req == NULL);
		cleanup_idev(idev, pctrl, pintr);
	}
	printf("PASS 3: failed SET_PROTOCOL handshakes still create UHID (typing preserved)\n");

	/* 4. Timeout -> UHID still created */
	{
		int pctrl, pintr;
		reset_mock(0x004c, 0x029f);
		struct input_device *idev = make_idev(&pctrl, &pintr);
		idev->req = make_req(0x004c, 0x029f);
		encrypt_notify(idev->intr_io, G_IO_OUT, idev);
		assert(M.uhid_create_calls == 0);
		assert(M.active_timer_cb != NULL);
		n = read(pctrl, buf, sizeof(buf));
		assert(n == 1 && buf[0] == 0x71);
		/* Fire timeout */
		M.active_timer_cb(M.active_timer_data);
		assert(M.uhid_create_calls == 1);
		assert(M.set_report_reply_calls == 0);
		assert(idev->report_req_pending == 0);
		assert(idev->req == NULL);
		cleanup_idev(idev, pctrl, pintr);
	}
	printf("PASS 4: timed-out SET_PROTOCOL still creates UHID (typing preserved)\n");

	/* 5. Disconnect while SET_PROTOCOL is pending -> clean cancel, no UHID create, no leak */
	{
		int pctrl, pintr;
		reset_mock(0x004c, 0x029f);
		struct input_device *idev = make_idev(&pctrl, &pintr);
		idev->req = make_req(0x004c, 0x029f);
		encrypt_notify(idev->intr_io, G_IO_OUT, idev);
		assert(M.uhid_create_calls == 0);
		assert(M.active_timer_id != 0);
		/* Simulate abrupt ctrl disconnect */
		assert(ctrl_watch_cb(idev->ctrl_io, G_IO_HUP, idev) == FALSE);
		assert(M.uhid_create_calls == 0);
		assert(M.active_timer_id == 0);
		assert(idev->report_req_pending == 0);
		assert(idev->req == NULL);
		cleanup_idev(idev, pctrl, pintr);
	}
	printf("PASS 5: disconnect during pending SET_PROTOCOL cancels cleanly with zero leaks\n");

	/* 6. Both policies require a real detach and a fresh 0x71. */
	for (int mode = 0; mode < 2; mode++) {
		uhid_state = (mode == 0) ? UHID_ENABLED : UHID_PERSIST;
		int pctrl, pintr;
		reset_mock(0x004c, 0x029f);
		struct input_device *idev = make_idev(&pctrl, &pintr);

		/* First connect */
		idev->req = make_req(0x004c, 0x029f);
		encrypt_notify(idev->intr_io, G_IO_OUT, idev);
		n = read(pctrl, buf, sizeof(buf));
		assert(n == 1 && buf[0] == 0x71);
		uint8_t ack = HIDP_TRANS_HANDSHAKE | HIDP_HSHK_SUCCESSFUL;
		assert(write(pctrl, &ack, 1) == 1);
		assert(hidp_recv_ctrl_message(idev->ctrl_io, idev) == true);
		assert(M.uhid_create_calls == 1);

		/* Disconnect */
		uhid_disconnect(idev, false);

		assert(!M.uhid_created);

		/* Reconnect */
		idev->req = make_req(0x004c, 0x029f);
		encrypt_notify(idev->intr_io, G_IO_OUT, idev);
		assert(M.uhid_create_calls == 1 && !M.uhid_replay_calls);
		n = read(pctrl, buf, sizeof(buf));
		assert(n == 1 && buf[0] == 0x71);
		assert(write(pctrl, &ack, 1) == 1);
		assert(hidp_recv_ctrl_message(idev->ctrl_io, idev) == true);
		assert(M.uhid_create_calls == 2 && !M.uhid_replay_calls);
		cleanup_idev(idev, pctrl, pintr);
	}
	printf("PASS 6: reconnect under both UHID_ENABLED and UHID_PERSIST sends 0x71 before fresh creation\n");

	/* 7. Direct uhid_start_connadd path + immediate send error fallback */
	{
		int pctrl, pintr;
		reset_mock(0x004c, 0x029f);
		struct input_device *idev = make_idev(&pctrl, &pintr);
		close(pctrl); /* force write error */
		pctrl = -1;
		struct hidp_connadd_req *req = make_req(0x004c, 0x029f);
		assert(uhid_start_connadd(idev, req) == 0);
		assert(M.uhid_create_calls == 1); /* fell back immediately */
		assert(idev->req == NULL);
		g_free(req->rd_data);
		g_free(req);
		close(pintr);
		input_device_free(idev);
	}
	printf("PASS 7: immediate ctrl write failure falls back to UHID create\n");

	/* 8. With an existing UHID node, GET_REPORT while SET_PROTOCOL is pending
	 *    returns EBUSY (no ctrl collision), and GET_REPORT after ACK succeeds! */
	{
		uhid_state = UHID_PERSIST;
		int pctrl, pintr;
		reset_mock(0x004c, 0x029f);
		struct input_device *idev = make_idev(&pctrl, &pintr);

		/* Initial connect -> UHID exists */
		idev->req = make_req(0x004c, 0x029f);
		encrypt_notify(idev->intr_io, G_IO_OUT, idev);
		n = read(pctrl, buf, sizeof(buf));
		assert(n == 1 && buf[0] == 0x71);
		uint8_t ack = HIDP_TRANS_HANDSHAKE | HIDP_HSHK_SUCCESSFUL;
		assert(write(pctrl, &ack, 1) == 1);
		assert(hidp_recv_ctrl_message(idev->ctrl_io, idev) == true);
		assert(M.uhid_create_calls == 1 && M.uhid_created);

		/* Exercise the busy guard even if setup starts with a live node. */
		idev->req = make_req(0x004c, 0x029f);
		encrypt_notify(idev->intr_io, G_IO_OUT, idev);
		assert(idev->report_req_pending == (HIDP_TRANS_SET_PROTOCOL | HIDP_PROTO_REPORT));
		n = read(pctrl, buf, sizeof(buf));
		assert(n == 1 && buf[0] == 0x71);

		/* While SET_PROTOCOL is pending, an accessory GET_REPORT must get EBUSY
		 * and NOT clobber report_req_pending or write to ctrl_io */
		struct uhid_event ev;
		memset(&ev, 0, sizeof(ev));
		ev.type = UHID_GET_REPORT;
		ev.u.get_report.id = 42;
		ev.u.get_report.rnum = 0x50;
		ev.u.get_report.rtype = UHID_FEATURE_REPORT;
		hidp_send_get_report(&ev, idev);
		assert(M.get_report_reply_calls == 1);
		assert(M.last_reply_status == EBUSY);
		assert(idev->report_req_pending == (HIDP_TRANS_SET_PROTOCOL | HIDP_PROTO_REPORT));
		n = read(pctrl, buf, sizeof(buf));
		assert(n < 0 && errno == EAGAIN);

		/* Now ACK SET_PROTOCOL -> UHID replayed */
		assert(write(pctrl, &ack, 1) == 1);
		assert(hidp_recv_ctrl_message(idev->ctrl_io, idev) == true);
		assert(M.uhid_replay_calls == 1);
		assert(idev->report_req_pending == 0);

		/* Subsequent GET_REPORT now goes out on ctrl_io and replies cleanly */
		hidp_send_get_report(&ev, idev);
		n = read(pctrl, buf, sizeof(buf));
		assert(n == 2 && buf[0] == (HIDP_TRANS_GET_REPORT | HIDP_DATA_RTYPE_FEATURE) && buf[1] == 0x50);
		uint8_t rsp[3] = { HIDP_TRANS_DATA | HIDP_DATA_RTYPE_FEATURE, 0x50, 0xaa };
		assert(write(pctrl, rsp, sizeof(rsp)) == (ssize_t)sizeof(rsp));
		assert(hidp_recv_ctrl_message(idev->ctrl_io, idev) == true);
		assert(M.get_report_reply_calls == 2);
		assert(M.last_reply_status == 0);
		assert(idev->report_req_pending == 0);
		cleanup_idev(idev, pctrl, pintr);
		uhid_state = UHID_ENABLED;
	}
	printf("PASS 8: EBUSY while SET_PROTOCOL pending; subsequent GET_REPORT succeeds after ACK\n");

	/* 9. Explicit connection_disconnect() while SET_PROTOCOL is pending cancels
	 *    it so a late ACK does not create UHID on a closing connection. */
	{
		int pctrl, pintr;
		reset_mock(0x004c, 0x0321);
		struct input_device *idev = make_idev(&pctrl, &pintr);
		idev->req = make_req(0x004c, 0x0321);
		encrypt_notify(idev->intr_io, G_IO_OUT, idev);
		assert(M.uhid_create_calls == 0);
		assert(idev->report_req_pending == (HIDP_TRANS_SET_PROTOCOL | HIDP_PROTO_REPORT));
		assert(connection_disconnect(idev, 0) == 0);
		assert(idev->report_req_pending == 0);
		assert(idev->req == NULL);
		assert(M.active_timer_id == 0);
		/* Late ACK arrives before watch tears down ctrl_io */
		uint8_t ack = HIDP_TRANS_HANDSHAKE | HIDP_HSHK_SUCCESSFUL;
		assert(write(pctrl, &ack, 1) == 1);
		assert(hidp_recv_ctrl_message(idev->ctrl_io, idev) == true);
		assert(M.uhid_create_calls == 0);
		cleanup_idev(idev, pctrl, pintr);
	}
	printf("PASS 9: connection_disconnect() cancels pending SET_PROTOCOL; late ACK ignored\n");

	/* Ordinary keyboards retain persistent UHID and replay without 0x71. */
	uhid_state = UHID_PERSIST;
	for (size_t i = 0; i < G_N_ELEMENTS(unaffected); i++) {
		int ctrl, intr;
		reset_mock(unaffected[i][0], unaffected[i][1]);
		struct input_device *idev = make_idev(&ctrl, &intr);
		for (int link = 0; link < 2; link++) {
			idev->req = make_req(M.vendor, M.product);
			encrypt_notify(idev->intr_io, G_IO_OUT, idev);
			assert(read(ctrl, buf, sizeof(buf)) < 0 && errno == EAGAIN);
			assert(uhid_disconnect(idev, false) == 0 && M.uhid_created);
		}
		assert(M.uhid_create_calls == 1 && M.uhid_replay_calls == 1);
		cleanup_idev(idev, ctrl, intr);
	}
	printf("PASS persistent UHID: 3 ordinary keyboard controls\n");
	test_early_input();
	unsigned int passed = 0;
	for (size_t i = 0; i < G_N_ELEMENTS(affected); i++) {
		for (int persist = 0; persist < 2; persist++) {
			uhid_state = persist ? UHID_PERSIST : UHID_ENABLED;
			for (int set = 0; set < 2; set++) {
				for (int intr_first = 0; intr_first < 2; intr_first++) {
					test_interrupted_report(affected[i][0],
						affected[i][1], set, intr_first);
					passed++;
				}
			}
		}
	}
	printf("PASS interrupted feature requests: %u reconnects\n", passed);
	return 0;
}
