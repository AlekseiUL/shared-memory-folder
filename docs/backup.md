# Backup and restore / Резервная копия

With all external writers idle, create a private directory on an **encrypted,
independent drive**. The two parts below belong to the same generation. The
files snapshot is plaintext and is readable by whoever controls the volume.
Replace the paths with paths chosen by the owner. Keep recovery credentials
available separately from the computer and drive.

```sh
python3 -m shared_folder --root "/path/to/Memory" backup --to "/drive/generation/files"
python3 -m shared_folder --root "/path/to/Memory" gbrain backup --out "/drive/generation/database.gbrain"
```

Keep the native archive and its neighboring registrations JSON together. After native restore and attach, run
`shared-folder --root "/restore/Memory" gbrain rebind --archive "/drive/generation/database.gbrain"`.
This checks the archive, document hashes and database entries before restoring the local registrations.

The first command copies the physical tree, verifies SHA-256 and file sizes,
records empty directories, and refuses unexpected links or special files.
The destination must be new. It excludes host-specific migration journals,
locks, GBrain binding settings and the active database. It preserves owner
execute permissions and restores directories and files for the owner only.
Back up unrelated providers and separately managed services via their own tools.
Coordinate external editors, Hermes and GBrain across both parts for one logical
restore point. The project CLI lock alone does not pause independent writers.

To rehearse, choose **new empty locations** and keep the old installation intact:

```sh
python3 -m shared_folder --root "/restore/Memory" restore --from "/drive/generation/files"
```

Open a familiar project and cross-check a known original and a Wiki link.
For the native database follow [the GBrain restore procedure](gbrain.en.md),
then attach and verify a known approved project. Test with old paths unavailable.
Record included sources, generation and successful readback. Configure profile
routes and per-agent permissions on the new host deliberately. A verified file
copy alone cannot restore an external provider, Git remote, login or running
agent service.
