import voluptuous as vol
import json

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, CONF_URL, CONF_HEADERS, CONF_NAME, DEFAULT_NAME

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): str,
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
        vol.Optional(CONF_HEADERS, default="{}"): str,   # 改为字符串
    }
)


class SSEConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """SSE 客户端配置流"""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}

        if user_input is not None:
            # 验证 URL
            url = user_input[CONF_URL]
            if not url.startswith(("http://", "https://")):
                errors[CONF_URL] = "invalid_url"

            # 验证 headers 是否为合法 JSON
            headers_str = user_input.get(CONF_HEADERS, "{}")
            try:
                headers_dict = json.loads(headers_str)
                if not isinstance(headers_dict, dict):
                    errors[CONF_HEADERS] = "invalid_json"
                else:
                    # 将解析后的字典存回 user_input
                    user_input[CONF_HEADERS] = headers_dict
            except json.JSONDecodeError:
                errors[CONF_HEADERS] = "invalid_json"

            if not errors:
                return self.async_create_entry(
                    title=user_input[CONF_NAME],
                    data=user_input,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=DATA_SCHEMA,
            errors=errors,
            description_placeholders={
                "headers_example": '{"Authorization": "Bearer token123"}'
            }
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return SSEOptionsFlowHandler(config_entry)


class SSEOptionsFlowHandler(config_entries.OptionsFlow):
    """选项流，支持修改已有配置"""

    def __init__(self, config_entry):
        #self.config_entry = config_entry
        pass

    async def async_step_init(self, user_input=None):
        errors = {}

        if user_input is not None:
            # 验证 URL
            url = user_input[CONF_URL]
            if not url.startswith(("http://", "https://")):
                errors[CONF_URL] = "invalid_url"

            # 验证 headers JSON
            headers_str = user_input.get(CONF_HEADERS, "{}")
            try:
                headers_dict = json.loads(headers_str)
                if not isinstance(headers_dict, dict):
                    errors[CONF_HEADERS] = "invalid_json"
                else:
                    user_input[CONF_HEADERS] = headers_dict
            except json.JSONDecodeError:
                errors[CONF_HEADERS] = "invalid_json"

            if not errors:
                # 更新配置条目数据
                data = {**self.config_entry.data, **user_input}
                self.hass.config_entries.async_update_entry(self.config_entry, data=data,title=data[CONF_NAME])
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                return self.async_create_entry(title="", data={})

        # 当前值（展示时把字典转回 JSON 字符串）
        current_url = self.config_entry.data.get(CONF_URL, "")
        current_name = self.config_entry.data.get(CONF_NAME, DEFAULT_NAME)
        current_headers = self.config_entry.data.get(CONF_HEADERS, {})
        current_headers_str = json.dumps(current_headers, indent=2)

        schema = vol.Schema(
            {
                vol.Required(CONF_URL, default=current_url): str,
                vol.Optional(CONF_NAME, default=current_name): str,
                vol.Optional(CONF_HEADERS, default=current_headers_str): str,
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
        )