#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "driver/gpio.h"
#include "driver/i2s_tdm.h"
#include "driver/mcpwm_cap.h"
#include "driver/usb_serial_jtag.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "esp_rom_crc.h"
#define MAX_STAMPS 32
static volatile unsigned blocks, errors;
static struct {
    uint32_t magic,seq,err,h,b,ht[8],bt[8];
    int16_t audio[512*3];
    uint32_t crc;
} packet;
static bool overflow(i2s_chan_handle_t h, i2s_event_data_t *e, void *ctx) {
    errors++;
    return false;
}
#define HEAD_DIV 120
#define BODY_SYNC_GPIO GPIO_NUM_5
#define HEAD_WS_GPIO GPIO_NUM_12

struct capture {
    volatile uint32_t count, dropped;
    uint32_t ticks[MAX_STAMPS];
};

static volatile bool armed;
static struct capture head_edges, body_edges, raw_edges;
static mcpwm_cap_channel_handle_t raw_channel;
static volatile bool raw_armed;
static i2s_chan_handle_t audio_rx;
static volatile uint32_t audio_bytes;
static uint32_t timer_hz;
static int16_t pcm[512 * 4];

static bool on_edge(mcpwm_cap_channel_handle_t ch,
                    const mcpwm_capture_event_data_t *ev, void *context)
{
    struct capture *events = context;
    if ((events == &raw_edges && !raw_armed) || (events != &raw_edges && !armed)) return false;
    uint32_t next = events->count;
    events->ticks[next % MAX_STAMPS] = ev->cap_value;
    events->count = next + 1;
    return false;
}

static void drain_audio(void *unused)
{
    for (;;) {
        size_t received = 0;
        if (i2s_channel_read(audio_rx, pcm, sizeof(pcm), &received, 100) != ESP_OK ||
            received != sizeof(pcm)) { errors++; continue; }
        int16_t *out = packet.audio;
        for (int i=0;i<512;i++) {
            out[3*i]=pcm[4*i];
            out[3*i+1]=pcm[4*i+2];
            out[3*i+2]=pcm[4*i+1];
        }
        packet.magic=0x34524248;
        packet.seq=blocks++;
        packet.err=errors;
        packet.h=head_edges.count;
        packet.b=body_edges.count;
        for (unsigned i=0;i<8;i++){
            packet.ht[i]=head_edges.ticks[(packet.h+MAX_STAMPS-8+i)%MAX_STAMPS];
            packet.bt[i]=body_edges.ticks[(packet.b+MAX_STAMPS-8+i)%MAX_STAMPS];
        }
        packet.crc=esp_rom_crc32_le(0,(uint8_t*)&packet,sizeof(packet)-4);
        for (size_t off=0;off<sizeof(packet);) {
            int n=usb_serial_jtag_write_bytes((uint8_t*)&packet+off,sizeof(packet)-off,pdMS_TO_TICKS(150));
            if(n<=0){errors++;break;}
            off+=n;
        }
    }
}

static void start_audio(void)
{
    i2s_chan_config_t chan = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    ESP_ERROR_CHECK(i2s_new_channel(&chan, NULL, &audio_rx));
    i2s_tdm_config_t cfg = {
        .clk_cfg = I2S_TDM_CLK_DEFAULT_CONFIG(24000),
        .slot_cfg = {
            .data_bit_width = I2S_DATA_BIT_WIDTH_16BIT,
            .slot_bit_width = I2S_SLOT_BIT_WIDTH_AUTO,
            .slot_mode = I2S_SLOT_MODE_STEREO,
            .slot_mask = I2S_TDM_SLOT0 | I2S_TDM_SLOT1 | I2S_TDM_SLOT2 | I2S_TDM_SLOT3,
            .ws_width = I2S_TDM_AUTO_WS_WIDTH,
            .ws_pol = false,
            .bit_shift = true,
            .left_align = false,
            .big_endian = false,
            .bit_order_lsb = false,
            .skip_mask = false,
            .total_slot = I2S_TDM_AUTO_SLOT_NUM,
        },
        .gpio_cfg = {
            .mclk = GPIO_NUM_10, .bclk = GPIO_NUM_11, .ws = HEAD_WS_GPIO,
            .din = GPIO_NUM_13, .dout = I2S_GPIO_UNUSED,
        },
    };
    cfg.clk_cfg.mclk_multiple = I2S_MCLK_MULTIPLE_256;
    ESP_ERROR_CHECK(i2s_channel_init_tdm_mode(audio_rx, &cfg));
    i2s_event_callbacks_t cb = {.on_recv_q_ovf = overflow};
    ESP_ERROR_CHECK(i2s_channel_register_event_callback(audio_rx, &cb, NULL));
}
static void begin(void) {
    armed = true;
    ESP_ERROR_CHECK(i2s_channel_enable(audio_rx));
    configASSERT(xTaskCreate(drain_audio, "drain_i2s", 2304, NULL, 5, NULL) == pdPASS);
}

static void start_capture(void)
{
    mcpwm_cap_timer_handle_t timer;
    mcpwm_capture_timer_config_t timer_cfg = {.group_id = 0, .clk_src = MCPWM_CAPTURE_CLK_SRC_DEFAULT};
    ESP_ERROR_CHECK(mcpwm_new_capture_timer(&timer_cfg, &timer));
    ESP_ERROR_CHECK(mcpwm_capture_timer_get_resolution(timer, &timer_hz));

    mcpwm_cap_channel_handle_t body_channel, head_channel;
    mcpwm_capture_channel_config_t body = {
        .gpio_num = BODY_SYNC_GPIO, .prescale = 1,
        .flags = {.pos_edge = 1, .pull_down = 1},
    };
    mcpwm_capture_channel_config_t head = {
        .gpio_num = HEAD_WS_GPIO, .prescale = HEAD_DIV,
        .flags = {.pos_edge = 1, .io_loop_back = 1},
    };
    ESP_ERROR_CHECK(mcpwm_new_capture_channel(timer, &body, &body_channel));
    ESP_ERROR_CHECK(mcpwm_new_capture_channel(timer, &head, &head_channel));
    head.prescale = 1;
    ESP_ERROR_CHECK(mcpwm_new_capture_channel(timer, &head, &raw_channel));
    mcpwm_capture_event_callbacks_t callbacks = {.on_cap = on_edge};
    ESP_ERROR_CHECK(mcpwm_capture_channel_register_event_callbacks(body_channel, &callbacks, &body_edges));
    ESP_ERROR_CHECK(mcpwm_capture_channel_register_event_callbacks(head_channel, &callbacks, &head_edges));
    ESP_ERROR_CHECK(mcpwm_capture_channel_register_event_callbacks(raw_channel, &callbacks, &raw_edges));
    ESP_ERROR_CHECK(mcpwm_capture_channel_enable(body_channel));
    ESP_ERROR_CHECK(mcpwm_capture_channel_enable(head_channel));
    ESP_ERROR_CHECK(mcpwm_capture_timer_enable(timer));
    ESP_ERROR_CHECK(mcpwm_capture_timer_start(timer));
}

void app_main(void)
{
    gpio_num_t stop[] = {GPIO_NUM_1, GPIO_NUM_2, GPIO_NUM_3, GPIO_NUM_7};
    for (unsigned i = 0; i < sizeof(stop) / sizeof(stop[0]); ++i) {
        ESP_ERROR_CHECK(gpio_set_level(stop[i], 0));
        ESP_ERROR_CHECK(gpio_set_direction(stop[i], GPIO_MODE_OUTPUT));
    }
    usb_serial_jtag_driver_config_t usb_cfg = {.tx_buffer_size = 49152, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb_cfg));
    setvbuf(stdout, NULL, _IONBF, 0);
    start_audio();
    start_capture();
    printf("CLOCK_READY %" PRIu32 "\n", timer_hz);
    for (;;) {
        uint8_t request;
        if (usb_serial_jtag_read_bytes(&request, 1, pdMS_TO_TICKS(40)) != 1) continue;
        if (request == 'a') {
            if (armed || blocks) continue;
            printf("STREAM_ARMED\n");
            vTaskDelay(pdMS_TO_TICKS(80));
            begin();
        } else if (request == '?') {
            printf("CLOCK_READY %" PRIu32 "\n", timer_hz);
        }
    }
}
