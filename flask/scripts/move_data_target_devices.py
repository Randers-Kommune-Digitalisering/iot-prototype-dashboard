"""One-time script: move all devices from one OS2IoT data target to another.

Devices are linked to a data target through payload decoder/data target
connections. For every connection on the source data target, each device is
added to a connection on the target data target that uses the same payload
decoder (reusing an existing connection or creating a new one). Only when all
devices are verified on the target are they removed from the source.

Usage (from the repository root, with the usual OS2_* environment variables set):
    python flask/scripts/move_data_target_devices.py --target 123 [--source 456] [--dry-run]

--source defaults to OS2_DATA_TARGET_ID.
"""
import argparse
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from os2client import OS2Client  # noqa: E402
from utils.config import OS2_API_BASE_URL, OS2_API_KEY, OS2_APPLICATION_ID, OS2_DATA_TARGET_ID, OS2_VERIFY  # noqa: E402

CONNECTION_ENDPOINT = "/iot-device-payload-decoder-data-target-connection"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("move_data_target_devices")


def get_connections(client: OS2Client, data_target_id: int) -> list:
    res = client._get(f"{CONNECTION_ENDPOINT}/byDataTarget/{data_target_id}")
    return res.get("data", []) if isinstance(res, dict) else []


def decoder_id_of(connection: dict):
    return (connection.get("payloadDecoder") or {}).get("id")


def device_ids_of(connection: dict) -> list:
    return [d.get("id") for d in connection.get("iotDevices", []) if d.get("id") is not None]


def collect_source_devices(client: OS2Client, source_id: int) -> dict:
    """Return {payload_decoder_id: [device_id, ...]} for the source data target."""
    devices_by_decoder: dict = {}
    for conn in get_connections(client, source_id):
        ids = devices_by_decoder.setdefault(decoder_id_of(conn), [])
        for device_id in device_ids_of(conn):
            if device_id not in ids:
                ids.append(device_id)
    return devices_by_decoder


def add_devices_to_target(client: OS2Client, target_id: int, devices_by_decoder: dict, dry_run: bool) -> None:
    target_connections = {decoder_id_of(c): c for c in get_connections(client, target_id)}

    for decoder_id, device_ids in devices_by_decoder.items():
        existing = target_connections.get(decoder_id)
        target_device_ids = device_ids_of(existing) if existing else []

        added = []
        for device_id in device_ids:
            if device_id in target_device_ids:
                logger.info(f"Device {device_id} already on data target {target_id} with decoder {decoder_id}; skipping")
                continue
            target_device_ids.append(device_id)
            added.append(device_id)
            logger.info(f"Adding device {device_id} to data target {target_id} (decoder {decoder_id})")

        if not added:
            continue

        payload = {"dataTargetId": target_id, "payloadDecoderId": decoder_id, "iotDeviceIds": target_device_ids}
        if dry_run:
            action = f"update connection {existing.get('id')}" if existing else "create connection"
            logger.info(f"[dry-run] Would {action} with {payload}")
        elif existing:
            client._put(f"{CONNECTION_ENDPOINT}/{existing.get('id')}", json=payload)
        else:
            client._post(CONNECTION_ENDPOINT, json=payload)


def verify_target(client: OS2Client, target_id: int, devices_by_decoder: dict) -> list:
    """Return list of (decoder_id, device_id) pairs missing on the target."""
    target_connections = {decoder_id_of(c): set(device_ids_of(c)) for c in get_connections(client, target_id)}
    return [
        (decoder_id, device_id)
        for decoder_id, device_ids in devices_by_decoder.items()
        for device_id in device_ids
        if device_id not in target_connections.get(decoder_id, set())
    ]


def remove_devices_from_source(client: OS2Client, source_id: int, devices_by_decoder: dict, dry_run: bool) -> None:
    moved = {(decoder_id, device_id) for decoder_id, ids in devices_by_decoder.items() for device_id in ids}

    # Re-fetch so devices added to the source while the script ran are kept
    for conn in get_connections(client, source_id):
        decoder_id = decoder_id_of(conn)
        remaining = [d for d in device_ids_of(conn) if (decoder_id, d) not in moved]
        connection_id = conn.get("id")

        if dry_run:
            action = "delete" if not remaining else f"update with remaining devices {remaining}"
            logger.info(f"[dry-run] Would {action} source connection {connection_id}")
        elif not remaining:
            client._delete(f"{CONNECTION_ENDPOINT}/{connection_id}")
            logger.info(f"Deleted source connection {connection_id} (decoder {decoder_id})")
        else:
            payload = {"dataTargetId": source_id, "payloadDecoderId": decoder_id, "iotDeviceIds": remaining}
            client._put(f"{CONNECTION_ENDPOINT}/{connection_id}", json=payload)
            logger.info(f"Updated source connection {connection_id}; {len(remaining)} device(s) not moved remain")


def main() -> int:
    parser = argparse.ArgumentParser(description="Move all devices from one OS2IoT data target to another.")
    parser.add_argument("--source", type=int, default=OS2_DATA_TARGET_ID, help="Source data target ID (default: OS2_DATA_TARGET_ID)")
    parser.add_argument("--target", type=int, required=True, help="Destination data target ID")
    parser.add_argument("--dry-run", action="store_true", help="Log planned changes without modifying anything")
    args = parser.parse_args()

    if args.source == args.target:
        logger.error("Source and target data target must differ")
        return 1

    client = OS2Client(base_url=OS2_API_BASE_URL, application_id=OS2_APPLICATION_ID, x_api_key=OS2_API_KEY, verify=OS2_VERIFY)
    try:
        devices_by_decoder = collect_source_devices(client, args.source)
        total = sum(len(ids) for ids in devices_by_decoder.values())
        logger.info(f"Found {total} device(s) across {len(devices_by_decoder)} decoder(s) on data target {args.source}")
        if total == 0:
            return 0

        add_devices_to_target(client, args.target, devices_by_decoder, args.dry_run)

        if not args.dry_run:
            missing = verify_target(client, args.target, devices_by_decoder)
            if missing:
                logger.error(f"{len(missing)} device(s) not found on target {args.target}; source left untouched: {missing}")
                return 1
            logger.info(f"All {total} device(s) verified on data target {args.target}")

        remove_devices_from_source(client, args.source, devices_by_decoder, args.dry_run)
        logger.info("Done")
        return 0
    finally:
        client._close()


if __name__ == "__main__":
    sys.exit(main())
