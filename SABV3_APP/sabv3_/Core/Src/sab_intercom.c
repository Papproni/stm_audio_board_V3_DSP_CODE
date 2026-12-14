/*
 * sab_intercom.c
 *
 *  Created on: Oct 11, 2024
 *      Author: pappr
 */

#include "sab_intercom.h"
#include "SAB_step_response.h"


// ----------------------------------GETTERS-------------------------------------------------
static void get_preset_data(struct sab_intercom_st *self)
{
	HAL_I2C_Mem_Read(self->i2c_h, self->slave_addr_u8,
					 SAB_I2C_REG_PRESETNUM, I2C_MEMADD_SIZE_8BIT,
					 (uint8_t*)&self->preset_data_un.all_u32, SAB_I2C_REG_PRESETNUM_LEN,
					 1000);
}
static void get_loop_data(struct sab_intercom_st *self, uint8_t loop_num_u8)
{
	HAL_I2C_Mem_Read(self->i2c_h, self->slave_addr_u8,
					 SAB_I2C_REG_LOOP1FX + loop_num_u8 - 1,
					 I2C_MEMADD_SIZE_8BIT,
					 (uint8_t*)self->loop_data->all_pau8, SAB_I2C_REG_LOOPFX_LEN,
					 1000);
}
static void get_fx_param(struct sab_intercom_st *self, uint8_t param_slot_u8)
{
	HAL_I2C_Mem_Read(self->i2c_h, self->slave_addr_u8,
					 SAB_I2C_REG_FXPARAM1 + param_slot_u8 - 1,
					 I2C_MEMADD_SIZE_8BIT,
					 (uint8_t*)&self->fx_param_pun[self->current_fx_in_edit][param_slot_u8 - 1].all_au8, SAB_I2C_REG_FXPARAM_LEN,
					 1000);
}

static void get_info(struct sab_intercom_st *self)
{
	HAL_I2C_Mem_Read(self->i2c_h, self->slave_addr_u8,
					 SAB_I2C_REG_INFO,
					 I2C_MEMADD_SIZE_8BIT,
					 (uint8_t*)&self->info_un.all_u8, SAB_I2C_REG_INFO_LEN,
					 1000);
}
static void get_loopbypass(struct sab_intercom_st *self)
{
	HAL_I2C_Mem_Read(self->i2c_h, self->slave_addr_u8,
					 SAB_I2C_REG_LOOPBYPASSSTATE,
					 I2C_MEMADD_SIZE_8BIT,
					 (uint8_t*)&self->loopbypass_un.all_u8, SAB_I2C_REG_LOOPBYPASSSTATE_LEN,
					 1000);
}

static void get_num_of_implemented_effects(struct sab_intercom_st *self)
{
	HAL_I2C_Mem_Read(self->i2c_h, self->slave_addr_u8,
					 SAB_I2C_REG_NUM_OF_IMPLEMENTED_EFFECTS,
					 I2C_MEMADD_SIZE_8BIT,
					 &self->num_of_implemented_effects, 1,
					 1000);
}

static void set_fx_table_offset(struct sab_intercom_st *self, uint16_t offset_u16)
{
	self->fx_table_offset_u16 = offset_u16;
	HAL_I2C_Mem_Write(self->i2c_h, self->slave_addr_u8,
					 SAB_I2C_REG_FX_TABLE_OFFSET,
					 I2C_MEMADD_SIZE_8BIT,
					 (uint8_t*)&self->fx_table_offset_u16, sizeof(uint16_t),
					 1000);
}

static void get_implemented_effects(struct sab_intercom_st *self)
{
	get_num_of_implemented_effects(self);

	while (!self->num_of_implemented_effects)
	{
	}

	self->implemented_fx_data_ptr = malloc(sizeof(fx_data_tst) * self->num_of_implemented_effects);
	if (NULL == self->implemented_fx_data_ptr)
	{
		return;
	}

	// The table (num * sizeof(fx_data_tst)) can exceed the 255-byte I2C frame limit:
	// fetch it in chunks of at most 255 bytes, writing the byte offset to the slave first
	uint32_t total_bytes_u32 = sizeof(fx_data_tst) * self->num_of_implemented_effects;
	uint32_t offset_u32 = 0;
	while (offset_u32 < total_bytes_u32)
	{
		uint32_t chunk_bytes_u32 = total_bytes_u32 - offset_u32;
		if (chunk_bytes_u32 > SAB_I2C_MAX_FRAME_LEN)
		{
			chunk_bytes_u32 = SAB_I2C_MAX_FRAME_LEN;
		}
		set_fx_table_offset(self, (uint16_t)offset_u32);

		HAL_I2C_Mem_Read(self->i2c_h, self->slave_addr_u8,
						 SAB_I2C_REG_IMPLEMENTED_EFFECTS,
						 I2C_MEMADD_SIZE_8BIT,
						 (uint8_t*)self->implemented_fx_data_ptr + offset_u32, chunk_bytes_u32,
						 1000);
		offset_u32 += chunk_bytes_u32;
	}
}

// ----------------------------------SETTERS-------------------------------------------------
static void set_fx_param(struct sab_intercom_st *self, uint8_t param_slot_u8, uint8_t new_value_u8)
{
	self->fx_param_pun[self->current_fx_in_edit][param_slot_u8 - 1].value_u8 = new_value_u8;

	HAL_I2C_Mem_Write(self->i2c_h, self->slave_addr_u8,
					  SAB_I2C_REG_FXPARAM1 + param_slot_u8 - 1,
					  I2C_MEMADD_SIZE_8BIT,
					  (uint8_t*)&self->fx_param_pun[self->current_fx_in_edit][param_slot_u8 - 1], SAB_I2C_REG_FXPARAM_LEN, 1000);
}

static void set_loopbypass(struct sab_intercom_st *self)
{
	HAL_I2C_Mem_Write(self->i2c_h, self->slave_addr_u8,
					  SAB_I2C_REG_LOOPBYPASSSTATE,
					  I2C_MEMADD_SIZE_8BIT,
					  (uint8_t*)&self->loopbypass_un.all_u8, SAB_I2C_REG_LOOPBYPASSSTATE_LEN, 1000);
}

static void set_current_fx_in_edit(struct sab_intercom_st *self, uint8_t fx_slot_u8)
{
	self->current_fx_in_edit = fx_slot_u8;
	HAL_I2C_Mem_Write(self->i2c_h, self->slave_addr_u8,
					  SAB_I2c_REG_CURRENT_FX,
					  I2C_MEMADD_SIZE_8BIT,
					  &self->current_fx_in_edit, sizeof(uint8_t), 1000);
}

/// @brief Saves data received from master (display)
/// @param self
/// @param buffer_pu8
/// @param size_u8
void sab_intercom_process_i2c_data(struct sab_intercom_st *self, uint8_t *buffer_pu8, uint8_t size_u8)
{
	memcpy((void*)self->get_reg_data_ptr(self), buffer_pu8, size_u8);
	/* Both USB SET_PARAM and display I2C writes pass here. Enforce ImRe's
	 * radio buttons even while the effect is OFF (no audio callback runs).
	 * This helper only edits six bytes; no coefficient math in the IRQ. */
    const unsigned fx=self->current_fx_in_edit;
    if (self->register_addr_u8>=SAB_I2C_REG_FXPARAM1 &&
        self->register_addr_u8<=SAB_I2C_REG_FXPARAM12 &&
        fx<NUM_OF_LOOPS*NUM_OF_FX_SLOTS_IN_LOOP && self->fx_param_pun[fx]!=NULL) {
        const unsigned loop=fx/NUM_OF_FX_SLOTS_IN_LOOP;
        const unsigned slot=fx%NUM_OF_FX_SLOTS_IN_LOOP;
        const char *name=slot==0 ? self->loop_data[loop].slot1.name :
                         slot==1 ? self->loop_data[loop].slot2.name : self->loop_data[loop].slot3.name;
        if (strncmp(name,"ImRe",sizeof(self->loop_data[loop].slot1.name))==0)
            SAB_step_response_normalize_parameters(self->fx_param_pun[fx],
                (int)(self->register_addr_u8-SAB_I2C_REG_FXPARAM1));
    }
	self->change_occured_flg = self->register_addr_u8;
}

/// @brief This function returns the data pointer which is adressed by the "register_addr_u8"
/// @param self
/// @return
uint32_t sab_intercom_get_reg_data_ptr(struct sab_intercom_st *self)
{

	switch (self->register_addr_u8)
	{
	case SAB_I2C_REG_PRESETNUM:
		return (uint32_t)&self->preset_data_un; // Returns pointer to the preset data union

	case SAB_I2C_REG_LOOP1FX:
		return (uint32_t)&self->loop_data[0]; // Returns pointer to the first loop

	case SAB_I2C_REG_LOOP2FX:
		return (uint32_t)&self->loop_data[1]; // Returns pointer to the second loop

	case SAB_I2C_REG_LOOP3FX:
		return (uint32_t)&self->loop_data[2]; // Returns pointer to the third loop

	case SAB_I2C_REG_LOOP4FX:
		return (uint32_t)&self->loop_data[3]; // Returns pointer to the fourth loop

	case SAB_I2C_REG_FXPARAM1:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][0]; // Returns pointer to the first FX parameter

	case SAB_I2C_REG_FXPARAM2:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][1]; // Returns pointer to the second FX parameter

	case SAB_I2C_REG_FXPARAM3:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][2]; // Returns pointer to the third FX parameter

	case SAB_I2C_REG_FXPARAM4:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][3]; // Returns pointer to the fourth FX parameter

	case SAB_I2C_REG_FXPARAM5:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][4]; // Returns pointer to the fifth FX parameter

	case SAB_I2C_REG_FXPARAM6:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][5]; // Returns pointer to the sixth FX parameter

	case SAB_I2C_REG_FXPARAM7:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][6]; // Returns pointer to the seventh FX parameter

	case SAB_I2C_REG_FXPARAM8:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][7]; // Returns pointer to the eighth FX parameter

	case SAB_I2C_REG_FXPARAM9:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][8]; // Returns pointer to the ninth FX parameter

	case SAB_I2C_REG_FXPARAM10:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][9]; // Returns pointer to the tenth FX parameter

	case SAB_I2C_REG_FXPARAM11:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][10]; // Returns pointer to the eleventh FX parameter

	case SAB_I2C_REG_FXPARAM12:
		return (uint32_t)&self->fx_param_pun[self->current_fx_in_edit][11]; // Returns pointer to the twelfth FX parameter

	case SAB_I2C_REG_INFO:
		return (uint32_t)&self->info_un; // Returns pointer to the info union

	case SAB_I2C_REG_SAVEPRESET:
		return (uint32_t)&self->save_un; // Returns pointer to the save union

	case SAB_I2C_REG_LOOPBYPASSSTATE:
		return (uint32_t)&self->loopbypass_un; // Returns pointer to the loop bypass union

	case SAB_I2C_REG_NUM_OF_IMPLEMENTED_EFFECTS:
		return (uint32_t)&self->num_of_implemented_effects;

	case SAB_I2C_REG_IMPLEMENTED_EFFECTS:
		return (uint32_t)self->implemented_fx_data_ptr + self->fx_table_offset_u16; // fx table at the chunked-read byte offset

	case SAB_I2C_REG_FX_TABLE_OFFSET:
		return (uint32_t)&self->fx_table_offset_u16; // low byte of the fx table byte offset

	case SAB_I2C_REG_FX_TABLE_OFFSET_HIGH:
		return (uint32_t)(&self->fx_table_offset_u16 + 1); // high byte of the fx table byte offset

	case SAB_I2c_REG_CURRENT_FX:
		return (uint32_t)&self->current_fx_in_edit;
	
	case SAB_I2C_REG_DSP_FW_UPDATE:
		return (uint32_t)&self->dsp_fw_update_flg;

	case SAB_I2C_REG_TUNER_DATA:
		return (uint32_t)&self->tuner_data_un;

	default:
		return 0; // Return NULL if the register enum is out of bounds
	}
}

uint8_t sab_intercom_get_reg_data_size(struct sab_intercom_st *self)
{
	switch (self->register_addr_u8)
	{
	case SAB_I2C_REG_PRESETNUM:
		return sizeof(sab_preset_num_tun); // Returns pointer to the preset data union

	case SAB_I2C_REG_LOOP1FX:
	case SAB_I2C_REG_LOOP2FX:
	case SAB_I2C_REG_LOOP3FX:
	case SAB_I2C_REG_LOOP4FX:
		return sizeof(sab_loop_num_tun); // Returns pointer to the fourth loop

	case SAB_I2C_REG_FXPARAM1:
	case SAB_I2C_REG_FXPARAM2:
	case SAB_I2C_REG_FXPARAM3:
	case SAB_I2C_REG_FXPARAM4:
	case SAB_I2C_REG_FXPARAM5:
	case SAB_I2C_REG_FXPARAM6:
	case SAB_I2C_REG_FXPARAM7:
	case SAB_I2C_REG_FXPARAM8:
	case SAB_I2C_REG_FXPARAM9:
	case SAB_I2C_REG_FXPARAM10:
	case SAB_I2C_REG_FXPARAM11:
	case SAB_I2C_REG_FXPARAM12:
		return sizeof(sab_fx_param_tun); // Returns pointer to the twelfth FX parameter

	case SAB_I2C_REG_INFO:
		return sizeof(sab_info_tun); // Returns pointer to the info union

	case SAB_I2C_REG_SAVEPRESET:
		return sizeof(sab_save_tun); // Returns pointer to the save union

	case SAB_I2C_REG_LOOPBYPASSSTATE:
		return sizeof(sab_loopbypass_tun); // Returns pointer to the loop bypass union

	case SAB_I2C_REG_NUM_OF_IMPLEMENTED_EFFECTS:
		return sizeof(uint8_t); // Returns pointer to the loop bypass union

	case SAB_I2C_REG_IMPLEMENTED_EFFECTS:
	{
		uint32_t total_u32 = sizeof(fx_data_tst) * self->num_of_implemented_effects;
		uint32_t offset_u32 = self->fx_table_offset_u16;
		if (offset_u32 >= total_u32){ return 0; }
		uint32_t remain_u32 = total_u32 - offset_u32;
		// The I2C NBYTES counter is 8-bit: one transaction carries at most 255 bytes, so the master reads the table in chunks
		return (remain_u32 > 255) ? 255 : (uint8_t)remain_u32;
	}

	case SAB_I2C_REG_FX_TABLE_OFFSET:
		return sizeof(uint16_t); // both offset bytes written in one transaction

	case SAB_I2C_REG_FX_TABLE_OFFSET_HIGH:
		return sizeof(uint8_t);

	case SAB_I2c_REG_CURRENT_FX:
		return sizeof(uint8_t);
		
	case SAB_I2C_REG_DSP_FW_UPDATE:
		return sizeof(uint8_t);

	case SAB_I2C_REG_TUNER_DATA:
		return sizeof(sab_tuner_data_tun);

	default:
		return 0; // Return NULL if the register enum is out of bounds
	}
}

float32_t conv_raw_to_param_value(uint8_t value, float32_t low, float32_t high) {
	float32_t v_f32 = value;
    return low + (v_f32 / 255.0f) * (high - low);
}

void add_parameter(sab_fx_param_tun *param_ptr, char *name, param_type_ten type, uint8_t value)
{
	strcpy(param_ptr->name, name);
	param_ptr->type_en = type;
	param_ptr->value_u8 = value;
}


// Macro to statically define FX data
#define DEFINE_FX_DATA(...) \
    const fx_data_tst IMPLEMENTED_FX_DATA[] = { __VA_ARGS__ }; \
    const size_t IMPLEMENTED_FX_DATA_COUNT = sizeof(IMPLEMENTED_FX_DATA) / sizeof(IMPLEMENTED_FX_DATA[0]);

// Catalogue RGB must match SAB_effects initializers (test_effect_catalog_colors.py).
DEFINE_FX_DATA(
	{.name = "Flanger",    .color = { 255, 0, 0 } },
	{.name = "MarkIIc",    .color = { 0, 255, 0 } },
	{.name = "ImRe",    .color = { 0, 200, 100 } },
	{.name = "hpf",    .color = { 255, 0, 0 } },
	{.name = "bandpass",    .color = { 255, 0, 0 } },
	{.name = "SIG_GEN", .color = { 10,50,50}},
	{.name = "Ptchdtcr", .color = { 100,100,100}},
	{.name = "Reverb",    .color = { 0, 0, 255 } },
	{.name = "Envelope",    .color = { 231, 111, 117 } },
	{.name = "Octave",     	.color = { 255, 0, 0 } },
	{.name = "CUSTOM_FX",    .color = { 255, 0, 0 } },
    {.name = "Delay", 		.color = { 0, 0, 255 } },
	{.name = "Boost",     	.color = { 0, 200, 100 } },
    {.name = "Chorus", 		.color = { 0, 100, 50 } },
    {.name = "Overdrive", 		.color = { 0, 255, 0 } },
    {.name = "Fuzz",     	.color = { 255, 0, 0 } },
	{.name = "Tremolo",     	.color = { 0, 255, 0 } },
	{.name = "Pitcshft",    .color = { 255, 0, 0 } },
    {.name = "Harmonizr",   .color = { 80, 180, 255 } },
    {.name = "Dumble",      .color = { 212, 175, 55 } },
    {.name = "TS808",       .color = { 30, 190, 70 } },
    {.name = "NoiseGate",   .color = { 100, 180, 220 } },
    {.name = "JCM800",      .color = { 210, 170, 65 } },
    {.name = "BE-OD",        .color = { 180, 38, 45 } },
    {.name = "Violin",       .color = { 155, 100, 210 } },
    {.name = "TriWave",      .color = { 80, 180, 255 } },
    {.name = "Phase90",      .color = { 220, 130, 50 } },
    {.name = "Capture",      .color = { 45, 190, 185 } }
);

// ----------------------------------INIT-------------------------------------------------
void init_intercom(struct sab_intercom_st *self, uint8_t slave_address_u8, I2C_HandleTypeDef *i2c_h)
{

//	SCB_InvalidateDCache_by_Addr((uint32_t *)self, sizeof(self));

	self->slave_addr_u8 = slave_address_u8 << 1;
	self->i2c_h = i2c_h;
	// GETTER function pointers
	self->get_preset_data = get_preset_data;
	self->get_loop_data = get_loop_data;
	self->get_fx_param = get_fx_param;
	self->get_info = get_info;
	self->get_loopbypass = get_loopbypass;

	self->get_implemented_effects = get_implemented_effects;
	self->num_of_implemented_effects = 0;
	self->implemented_fx_data_ptr = NULL;
	self->current_fx_in_edit = 0;
	self->save_un.save_command = 0;
	// SETTER function pointers
	self->set_fx_param = set_fx_param;
	self->set_loopbypass = set_loopbypass;
	self->set_current_fx_in_edit = set_current_fx_in_edit;

	self->process_rx_buffer = sab_intercom_process_i2c_data;
	self->get_reg_data_ptr = sab_intercom_get_reg_data_ptr;
	self->get_reg_data_len = sab_intercom_get_reg_data_size;
	self->change_occured_flg = 0;

	self->dsp_fw_update_flg = 0;

	self->preset_data_un.preset_Major_u8 = 'A';
	self->preset_data_un.preset_Minor_u8 = 1;

	for (int i = 0; i < (NUM_OF_LOOPS); i++)
	{
		strcpy(self->loop_data[i].slot1.name,"NONE\0");
		strcpy(self->loop_data[i].slot2.name,"NONE\0");
		strcpy(self->loop_data[i].slot3.name,"NONE\0");
	}

	self->info_un.dsp_info_st.dsp_fw_ver_major_u8 = 0;
	self->info_un.dsp_info_st.dsp_fw_ver_minor_u8 = 1;
	self->info_un.dsp_info_st.dsp_update_date_day_u8 = 27;
	self->info_un.dsp_info_st.dsp_update_date_month_u8 = 10;
	self->info_un.dsp_info_st.dsp_update_date_year_u8 = 24;

	self->loopbypass_un.L12 = 1; // open
	self->loopbypass_un.L23 = 0; // closed
	self->loopbypass_un.L34 = 1; // open

	self->num_of_implemented_effects = IMPLEMENTED_FX_DATA_COUNT;
	self->implemented_fx_data_ptr = IMPLEMENTED_FX_DATA;
	self->fx_table_offset_u16 = 0;
}


