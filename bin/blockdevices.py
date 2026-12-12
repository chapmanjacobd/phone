#!/usr/bin/python3
import argparse
import json
import os
import re
import subprocess
from glob import glob
from typing import Dict, List


def get_block_device_info() -> List[Dict[str, str]]:
    block_devices = glob('/sys/block/*')
    udev_output = subprocess.check_output(['udevadm', 'info', '--json=short', *block_devices], text=True)
    udev_output = [json.loads(l) for l in udev_output.splitlines()]

    devices = [d for d in udev_output if (d.get("ID_FS_TYPE") or '') != "swap"]
    return devices


def filter_and_sort_devices(args, devices: List[Dict[str, str]]) -> List[Dict[str, str]]:
    filtered_devices = []
    # grep -vE '^DEVNAME=/dev/(loop|zram)'
    for device in devices:
        if re.match(r'^/dev/(loop|zram)', device['DEVNAME']):
            continue
        id_bus = device.get("ID_BUS")
        if args.usb and (id_bus is None or id_bus != 'usb'):
            continue
        filtered_devices.append(device)

    # Convert USEC_INITIALIZED to an integer for numerical sorting
    sorted_devices = [
        d['DEVNAME'] for d in sorted(filtered_devices, key=lambda x: int(x.get('USEC_INITIALIZED', 0)), reverse=True)
    ]

    return sorted_devices


def get_mountpoints():
    lsblk_output = subprocess.check_output(['lsblk', '-J', '-p', '-o', 'NAME,MOUNTPOINT'], text=True)
    data = json.loads(lsblk_output)

    mounts = {}
    # devices with a mounted child, such as a LUKS/LVM container
    held_mounts = set()

    def walk(device):
        path = os.path.realpath(device["name"]) if device["name"].startswith("/dev/mapper/") else device["name"]
        mountpoint = device["mountpoint"]
        if mountpoint == "[SWAP]":
            mountpoint = None
        mounts[path] = mountpoint

        child_mounted = False
        for child in device.get("children", []):
            child_mounted = walk(child) or child_mounted

        if child_mounted:
            held_mounts.add(path)
        return bool(mountpoint) or child_mounted

    for device in data['blockdevices']:
        walk(device)

    return mounts, held_mounts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description="Finds and displays block devices/partitions, sorted by initialization time"
    )
    parser.add_argument('--mountpoints', action='store_true')
    parser.add_argument('--unmounted', action='store_true')
    parser.add_argument('--usb', action='store_true')

    args = parser.parse_args()

    device_data = get_block_device_info()
    sorted_devices = filter_and_sort_devices(args, device_data)
    mounts, held_mounts = get_mountpoints()

    for base_path in sorted_devices:
        base_mount = {part_path: mountpoint for part_path, mountpoint in mounts.items() if part_path == base_path}
        partition_mounts = {
            part_path: mountpoint
            for part_path, mountpoint in mounts.items()
            if part_path.startswith(base_path) and part_path != base_path
        }

        if not partition_mounts:
            for dev_path, mountpoint in base_mount.items():
                if args.unmounted:
                    if not mountpoint and dev_path not in held_mounts:
                        print(dev_path)
                elif args.mountpoints:
                    if mountpoint:
                        print(mountpoint)
                else:
                    print(dev_path)
        else:
            for part_path, mountpoint in partition_mounts.items():
                if args.unmounted:
                    if not mountpoint and part_path not in held_mounts:
                        print(part_path)
                elif args.mountpoints:
                    if mountpoint:
                        print(mountpoint)
                else:
                    print(part_path)
