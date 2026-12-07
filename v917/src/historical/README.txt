historical/ - NOT PART OF dev_v915

Everything in this folder was inherited from earlier SafeStep versions when the build folder was copied. These files
name or start OTHER builds (v7.5, v7.6, v7.7, v7.8, v7.9, the v9.0 RC, v9.1 ...). They are kept for the record only,
are not executable here, and must not be used as this build's launchers, live checks, autostart or tools.

 - live_check_*.sh         v7.6c live check: starts dev_v76 and RECORDS frames in its normal mode
 - autostart/              the v9.0 RC's systemd unit and installer (they start rc_v90, not this build)
 - *_v75_copy.sh.txt, esp32/apply_port_fix_v75.sh   helpers that act on the v7.5 prototype
 - tests/                  cross-version comparisons and tools with other builds' paths built in
 - docs/                   documents and checksum lists of earlier versions

This build's entry points are: start.sh, stop.sh, supervisor.py, detect_demo.py, tests/run_tests.sh,
tests/depth_replay.py, tests/main_harness.py.  There is no autostart for this build.
