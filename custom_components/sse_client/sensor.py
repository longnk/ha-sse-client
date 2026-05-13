import asyncio
import logging
import aiohttp
from datetime import datetime
from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
SSE_TIMEOUT = aiohttp.ClientTimeout(connect=10)

async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
):
    config = hass.data[DOMAIN][entry.entry_id]
    sensor = SSESensor(config["name"], config["url"], config["headers"], entry.entry_id)
    async_add_entities([sensor])
    # 启动逻辑完全在传感器内部

class SSESensor(SensorEntity):
    def __init__(self, name: str, url: str, headers: dict, entry_id: str):
        self._attr_name = name
        self._url = url
        self._headers = headers
        self._entry_id = entry_id
        # 唯一标识符，使实体可在 UI 中管理
        self._attr_unique_id = f"{entry_id}_sse_client_sensor"
        self._task: asyncio.Task | None = None
        # 状态设为 None 或上次时间戳
        self._attr_native_value = None
        self._attr_available = False
        # 存储完整消息和更新时间
        self._attr_extra_state_attributes = {
            "message_id": None,
            "event_type": None,
            "message_data": None,
            "timestamp": None
        }

    async def async_added_to_hass(self):
        """实体添加到 HA 时注册启动触发器"""
        if self.hass.is_running:
            _LOGGER.debug("HA 已在运行，立即启动 SSE 连接")
            self.hass.async_create_task(self._start_connection())
        else:
            _LOGGER.debug("HA 尚未运行，注册 HOMEASSISTANT_STARTED 监听")
            self.hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STARTED, self._on_hass_started
            )

    @callback
    def _on_hass_started(self, event):
        _LOGGER.debug("收到 HOMEASSISTANT_STARTED 事件")
        self.hass.async_create_task(self._start_connection())

    async def _start_connection(self):
        if self._task is not None and not self._task.done():
            _LOGGER.debug("已有连接任务，跳过")
            return
        _LOGGER.info("启动 SSE 连接任务")
        self._task = asyncio.create_task(self._listen())
        self._task.add_done_callback(self._on_task_done)

    def _on_task_done(self, task: asyncio.Task):
        if task.cancelled():
            _LOGGER.debug("SSE 监听任务已取消")
        elif task.exception():
            _LOGGER.error("SSE 监听任务异常: %s", task.exception())
        else:
            _LOGGER.debug("SSE 监听任务正常结束")
        # 无论何种原因结束，都尝试重新连接（除非实体已被移除）
        self.hass.async_create_task(self._retry_connection())

    async def _retry_connection(self):
        await asyncio.sleep(10)
        if self._task is None or self._task.done():
            _LOGGER.info("尝试重新连接 SSE")
            await self._start_connection()

    async def _listen(self):
        headers = self._headers.copy()
        headers["Accept"] = "text/event-stream"
        headers["Cache-Control"] = "no-cache"

        async with aiohttp.ClientSession() as session:
            while True:
                try:
                    _LOGGER.debug("尝试连接 SSE: %s", self._url)
                    async with session.get(self._url, headers=headers, timeout=SSE_TIMEOUT) as resp:
                        if resp.status != 200:
                            _LOGGER.error("SSE 连接失败 HTTP %d", resp.status)
                            await asyncio.sleep(10)
                            continue
                        self._attr_available = True
                        self.async_write_ha_state()

                        _LOGGER.info("已连接到 SSE 流: %s", self._url)
                        current_message_id = None
                        current_event_type = None
                        current_message_data = ""
                        async for line in resp.content:
                            if self._task and self._task.cancelled():
                                return
                            line = line.decode("utf-8").strip()
                            if line == "":
                                # 空行表示消息结束
                                if current_message_data:
                                    now = datetime.now().isoformat(timespec='seconds')
                                    # 更新传感器状态和属性...
                                    self._attr_native_value = current_message_id
                                    self._attr_extra_state_attributes["message_id"] = current_message_id
                                    self._attr_extra_state_attributes["event_type"] = current_event_type
                                    self._attr_extra_state_attributes["message_data"] = current_message_data
                                    self._attr_extra_state_attributes["timestamp"] = now
                                    self.async_write_ha_state()
                                    _LOGGER.debug("收到数据 (长度 %d)，状态更新时间戳: %s", len(current_message_data), now)

                                    current_message_id = None
                                    current_event_type = None
                                    current_message_data = ""
                                continue
                            if line.startswith("id:"):
                                current_message_id = line[3:].lstrip()
                            elif line.startswith("event:"):
                                current_event_type = line[6:].lstrip()                               
                            elif line.startswith("data:"):
                                data_content = line[5:].lstrip()
                                if current_message_data:
                                    current_message_data += "\n" + data_content
                                else:
                                    current_message_data = data_content


                except asyncio.CancelledError:
                    _LOGGER.info("SSE 监听任务被取消")
                    return
                except aiohttp.ClientError as err:
                    _LOGGER.error("网络错误: %s，10秒后重试", err)
                except Exception as err:
                    _LOGGER.exception("未知错误: %s", err)
                # 连接失败，标记不可用并等待后重试
                self._attr_available = False
                self.async_write_ha_state()
                for _ in range(10):
                    if self._task and self._task.cancelled():
                        return
                    await asyncio.sleep(1)

    async def async_will_remove_from_hass(self):
        if self._task and not self._task.done():
            self._task.cancel()
            await self._task