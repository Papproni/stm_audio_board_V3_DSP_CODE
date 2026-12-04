#include "AD1939_driver.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY

/* The current single-lane, eight-slot board supports 48/96 kHz. */
#if SAB_EFFECT_SAMPLE_RATE_HZ == 48000U
#define AD1939_RATE_MODE 0U
#elif SAB_EFFECT_SAMPLE_RATE_HZ == 96000U
#define AD1939_RATE_MODE 1U
#else
#error Unsupported SABv3 codec rate
#endif

#define AD1939_PLL_LOCKED (1U << 3)
#define AD1939_PLL_DLRCLK_IDLE 0x3EU
#define AD1939_PLL_DLRCLK_ACTIVE 0xBEU

static SPI_HandleTypeDef *AD1939_spi;

/* Boot-time hardware readback for SWD inspection. */
volatile uint8_t ad1939_registers[AD1939_ADC_Control_2 + 1U];
volatile int ad1939_init_result;

int ad1939_write_reg(uint8_t reg_address, uint8_t data)
{
    uint8_t tx[] = {AD1939_Global_Address_Write, reg_address, data};
    uint8_t rx[sizeof(tx)];
    return HAL_SPI_TransmitReceive(AD1939_spi, tx, rx, sizeof(tx), 10);
}

int ad1939_read_reg(uint8_t reg_address, uint8_t *data)
{
    uint8_t tx[] = {AD1939_Global_Address_Read, reg_address, 0};
    uint8_t rx[sizeof(tx)];
    HAL_StatusTypeDef status = HAL_SPI_TransmitReceive(AD1939_spi, tx, rx, sizeof(tx), 10);
    if (status == HAL_OK) *data = rx[2];
    return status;
}

int ad1939_init(SPI_HandleTypeDef *hspi_codec)
{
    static const uint8_t config[][2] = {
        {AD1939_PLL_Control_1, 0x04}, /* PLL clocks for ADC/DAC, on-chip VREF disabled */
        {AD1939_DAC_Control_0, 0x40U | (AD1939_RATE_MODE << 1)}, /* TDM, one-bit delay */
        {AD1939_DAC_Control_1, 0x04}, /* slave, 256 BCLKs per frame */
        {AD1939_DAC_Control_2, 0x00}, /* 24-bit */
        {AD1939_DAC_Mutes, 0x00},
        {AD1939_DAC_Vol_L2, 0x00},
        {AD1939_DAC_Vol_R2, 0x00},
        {AD1939_ADC_Control_0, AD1939_RATE_MODE << 6},
        {AD1939_ADC_Control_1, 0x20}, /* 24-bit TDM, one-bit delay */
        {AD1939_ADC_Control_2, 0x20}, /* slave, 256 BCLKs per frame, 50/50 FS */
    };
    AD1939_spi = hspi_codec;
    if (ad1939_write_reg(AD1939_PLL_Control_0, AD1939_PLL_DLRCLK_IDLE | 1U) != HAL_OK) return -1;
    for (unsigned i = 0; i < sizeof(config) / sizeof(config[0]); ++i) {
        if (ad1939_write_reg(config[i][0], config[i][1]) != HAL_OK) return -1;
    }
    /* SAI master supplies DLRCLK before we enter this function. */
    if (ad1939_write_reg(AD1939_PLL_Control_0, AD1939_PLL_DLRCLK_IDLE) != HAL_OK) return -1;
    for (unsigned poll = 0; poll < 20U; ++poll) {
        uint8_t status;
        HAL_Delay(5);
        if (ad1939_read_reg(AD1939_PLL_Control_1, &status) != HAL_OK) return -2;
        if (status & AD1939_PLL_LOCKED) break;
    }
    for (uint8_t reg = 0; reg <= AD1939_ADC_Control_2; ++reg) {
        uint8_t value;
        if (ad1939_read_reg(reg, &value) != HAL_OK) return -2;
        ad1939_registers[reg] = value;
    }
    if (!(ad1939_registers[AD1939_PLL_Control_1] & AD1939_PLL_LOCKED)) return -3;
    if (ad1939_registers[AD1939_PLL_Control_0] != AD1939_PLL_DLRCLK_IDLE) return -4;
    for (unsigned i = 0; i < sizeof(config) / sizeof(config[0]); ++i) {
        uint8_t actual = ad1939_registers[config[i][0]];
        if (config[i][0] == AD1939_PLL_Control_1) actual &= (uint8_t)~AD1939_PLL_LOCKED;
        if (actual != config[i][1]) return -4;
    }
    if (ad1939_write_reg(AD1939_PLL_Control_0, AD1939_PLL_DLRCLK_ACTIVE) != HAL_OK) return -1;
    uint8_t clock;
    if (ad1939_read_reg(AD1939_PLL_Control_0, &clock) != HAL_OK) return -2;
    ad1939_registers[AD1939_PLL_Control_0] = clock;
    return clock == AD1939_PLL_DLRCLK_ACTIVE ? 0 : -4;
}
