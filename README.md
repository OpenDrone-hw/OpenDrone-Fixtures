# OpenDrone-Fixtures

> [!WARNING]
> This repository is archived and no longer maintained.
> `Station-Plates/` was generated and never built or tested: do not make fixtures from it.
> The four `OpenESC-*` folders are the boards we used for batch 1. Their READMEs contain errors: check wiring and contacts in the KiCad files against your ESC.

Test fixtures, flashing jigs and other bench boards for the OpenDrone hardware
line. 

| Directory | For | What |
|---|---|---|
| `OpenESC-20x20-QC/` | [OpenESC-20x20](https://github.com/OpenDrone-hw/OpenESC-20x20) | Press-contact QC fixture, a negative of the ESC contact face |
| `OpenESC-20x20-Flashing/` | [OpenESC-20x20](https://github.com/OpenDrone-hw/OpenESC-20x20) | ST-LINK pogo-pin SWD flashing station. |
| `OpenESC-30x30-QC/` | [OpenESC-30x30](https://github.com/OpenDrone-hw/OpenESC-30x30) | Press-contact QC fixture, a negative of the ESC contact face |
| `OpenESC-30x30-Flashing/` | [OpenESC-30x30](https://github.com/OpenDrone-hw/OpenESC-30x30) | ST-LINK pogo-pin SWD flashing station. |
| `OpenMotor-Seesaw/` | OpenMotor | Filming and demo jig: five laser-cut ply plates and one printed motor mount, seesaw on an M8 bolt in two 608ZZ, parametric generator and 3D viewer; not a KiCad project |
| `Station-Plates/` | OpenESC-20x20, OpenESC-30x30, OpenFC-Lite-Mini, OpenFC-Lite, OpenRX-Lite-UFL, OpenRX-Mono | Test fixtures for the functional test of the assembled boards, one per board: plates, spring pins, bought parts, drawings and STEP, generated from the released board; not a KiCad project |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Hardware licensed under [CERN-OHL-S-2.0](https://ohwr.org/cern_ohl_s_v2.txt),
see [LICENSE](LICENSE).
