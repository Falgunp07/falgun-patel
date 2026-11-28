"""Prepare every station before running any single- or cross-station sensor check."""
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta

from detection import check_station
from flags import Flag
from humidity import check_humidity
from regional import location_flag, regional_checks
from temperature import check_temperatures
from readers import Observation, Pack


@dataclass(frozen=True)
class SensorSeries:
    metadata: Mapping[str, str]
    interval: timedelta
    observations: tuple[Observation, ...]


SensorCheck = Callable[[Mapping[str, SensorSeries]], Iterable[Flag]]


def analyze_pack(
    pack: Pack, sensor_checks: Iterable[SensorCheck] = ()
) -> tuple[list[Flag], list[str]]:
    network = {}
    flags = []
    review = []
    for station in pack.stations:
        station_id = station.metadata["station_id"]
        if station_id in network:
            raise ValueError(f"Repeated station ID: {station_id}")
        result = check_station(station)
        interval = timedelta(minutes=int(station.metadata["logger_interval_min"]))
        network[station_id] = SensorSeries(station.metadata, interval, result.retained)
        disputed = location_flag(station, network[station_id])
        if disputed:
            flags.append(disputed)
            metadata = dict(station.metadata)
            metadata.pop("lat", None)
            network[station_id] = SensorSeries(metadata, interval, result.retained)
        flags.extend(result.flags)
        review.extend(f"{station_id} {message}" for message in result.review)
    temperature_flags, temperature_review = check_temperatures(network)
    flags.extend(temperature_flags)
    review.extend(temperature_review)
    flags.extend(check_humidity(network))
    regional_flags, regional_review = regional_checks(network, pack.maintenance)
    flags.extend(regional_flags)
    review.extend(regional_review)
    for check in sensor_checks:
        flags.extend(check(network))
    return flags, review
