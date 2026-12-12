"""Sensor platform for Paperless-ngx."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfInformation
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util.unit_conversion import InformationConverter

from .aiopaperless import ServiceStatus, Statistics, SystemStatus
from .coordinator import (
    PaperlessAsnCoordinator,
    PaperlessConfigEntry,
    PaperlessCoordinator,
    PaperlessStatisticCoordinator,
    PaperlessStatusCoordinator,
)
from .entity import PaperlessEntity

PARALLEL_UPDATES = 0


SERVICE_STATE_OPTIONS = [
    item.value.lower() for item in ServiceStatus if item is not ServiceStatus.UNKNOWN
]


def _service_state(status: ServiceStatus) -> str | None:
    """Return the sensor state of a service, or None if it is unknown."""
    return None if status is ServiceStatus.UNKNOWN else status.value.lower()


def _gigabytes(size: int) -> float:
    """Return a size in bytes as gigabytes, rounded to two decimals."""
    return round(
        InformationConverter().convert(
            size, UnitOfInformation.BYTES, UnitOfInformation.GIGABYTES
        ),
        2,
    )


@dataclass(frozen=True, kw_only=True)
class PaperlessEntityDescription[DataT](SensorEntityDescription):
    """Describes Paperless-ngx sensor entity."""

    value_fn: Callable[[DataT], StateType]


SENSOR_STATISTICS: tuple[PaperlessEntityDescription[Statistics], ...] = (
    PaperlessEntityDescription[Statistics](
        key="documents_total",
        translation_key="documents_total",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.documents_total,
    ),
    PaperlessEntityDescription[Statistics](
        key="documents_inbox",
        translation_key="documents_inbox",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.documents_inbox,
    ),
    PaperlessEntityDescription[Statistics](
        key="characters_count",
        translation_key="characters_count",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.character_count,
        entity_registry_enabled_default=False,
    ),
    PaperlessEntityDescription[Statistics](
        key="tag_count",
        translation_key="tag_count",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.tag_count,
        entity_registry_enabled_default=False,
    ),
    PaperlessEntityDescription[Statistics](
        key="correspondent_count",
        translation_key="correspondent_count",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.correspondent_count,
        entity_registry_enabled_default=False,
    ),
    PaperlessEntityDescription[Statistics](
        key="document_type_count",
        translation_key="document_type_count",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.document_type_count,
        entity_registry_enabled_default=False,
    ),
)

SENSOR_STATUS: tuple[PaperlessEntityDescription[SystemStatus], ...] = (
    PaperlessEntityDescription[SystemStatus](
        key="storage_total",
        translation_key="storage_total",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _gigabytes(data.storage.total),
    ),
    PaperlessEntityDescription[SystemStatus](
        key="storage_available",
        translation_key="storage_available",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _gigabytes(data.storage.available),
    ),
    PaperlessEntityDescription[SystemStatus](
        key="database_status",
        translation_key="database_status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        options=SERVICE_STATE_OPTIONS,
        value_fn=lambda data: _service_state(data.database.status),
    ),
    PaperlessEntityDescription[SystemStatus](
        key="index_status",
        translation_key="index_status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        options=SERVICE_STATE_OPTIONS,
        value_fn=lambda data: _service_state(data.tasks.index_status),
    ),
    PaperlessEntityDescription[SystemStatus](
        key="classifier_status",
        translation_key="classifier_status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        options=SERVICE_STATE_OPTIONS,
        value_fn=lambda data: _service_state(data.tasks.classifier_status),
    ),
    PaperlessEntityDescription[SystemStatus](
        key="celery_status",
        translation_key="celery_status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        options=SERVICE_STATE_OPTIONS,
        value_fn=lambda data: _service_state(data.tasks.celery_status),
    ),
    PaperlessEntityDescription[SystemStatus](
        key="redis_status",
        translation_key="redis_status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        options=SERVICE_STATE_OPTIONS,
        value_fn=lambda data: _service_state(data.tasks.redis_status),
    ),
    PaperlessEntityDescription[SystemStatus](
        key="sanity_check_status",
        translation_key="sanity_check_status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        options=SERVICE_STATE_OPTIONS,
        value_fn=lambda data: _service_state(data.tasks.sanity_check_status),
    ),
)

SENSOR_NEXT_ASN = PaperlessEntityDescription[int](
    key="next_asn",
    translation_key="next_archive_serial_number",
    entity_registry_enabled_default=False,
    value_fn=lambda data: data,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PaperlessConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Paperless-ngx sensors."""

    entities: list[PaperlessSensor] = []

    entities += [
        PaperlessSensor[PaperlessStatisticCoordinator](
            coordinator=entry.runtime_data.statistics,
            description=description,
        )
        for description in SENSOR_STATISTICS
    ]

    entities += [
        PaperlessSensor[PaperlessStatusCoordinator](
            coordinator=entry.runtime_data.status,
            description=description,
        )
        for description in SENSOR_STATUS
    ]

    entities.append(
        PaperlessSensor[PaperlessAsnCoordinator](
            coordinator=entry.runtime_data.next_asn,
            description=SENSOR_NEXT_ASN,
        )
    )

    async_add_entities(entities)


class PaperlessSensor[CoordinatorT: PaperlessCoordinator](
    PaperlessEntity[CoordinatorT], SensorEntity
):
    """Defines a Paperless-ngx sensor entity."""

    entity_description: PaperlessEntityDescription

    @property
    @override
    def native_value(self) -> StateType:
        """Return the current value of the sensor."""
        return self.entity_description.value_fn(self.coordinator.data)
