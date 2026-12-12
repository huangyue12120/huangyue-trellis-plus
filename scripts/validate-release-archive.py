import hashlib
import posixpath
import sys
import tarfile


def archive_members(archive, folder):
    members = {}
    links = set()
    for member in archive.getmembers():
        name = member.name.rstrip("/")
        if (
            not name
            or any(character in name for character in ("\\", "\r", "\n"))
            or any(part in ("", ".", "..") for part in name.split("/"))
            or not (name == folder or name.startswith(folder + "/"))
            or name in members
            or not (member.isfile() or member.isdir() or member.issym() or member.islnk())
        ):
            raise ValueError("Unsafe archive entry: " + member.name)
        members[name] = member
        if member.issym() or member.islnk():
            links.add(name)
    if not members:
        raise ValueError("Empty archive")
    regular_files = {name for name, member in members.items() if member.isfile()}
    for name, member in members.items():
        parents = name.split("/")[:-1]
        if any("/".join(parents[:depth]) in links for depth in range(1, len(parents) + 1)):
            raise ValueError("Archive entry traverses a link: " + name)
        if name not in links:
            continue
        linkname = member.linkname
        target = posixpath.normpath(
            posixpath.join(posixpath.dirname(name), linkname)
            if member.issym()
            else linkname
        )
        if (
            posixpath.isabs(linkname)
            or any(character in linkname for character in ("\\", "\r", "\n"))
            or not (target == folder or target.startswith(folder + "/"))
            or (member.islnk() and target not in regular_files)
        ):
            raise ValueError("Unsafe archive link: " + name)
        target_parts = target.split("/")
        if any("/".join(target_parts[:depth]) in links for depth in range(1, len(target_parts) + 1)):
            raise ValueError("Archive link targets another link: " + name)
    return members


def validate_archive(filename, folder):
    with tarfile.open(filename, "r:gz") as archive:
        archive_members(archive, folder)


def package_entries(filename):
    entries = {}
    with tarfile.open(filename, "r:gz") as archive:
        for name, member in archive_members(archive, "package").items():
            if member.isfile():
                digest = hashlib.sha256()
                with archive.extractfile(member) as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                kind, contents = "file", digest.hexdigest()
            elif member.isdir():
                kind, contents = "directory", None
            else:
                kind = "symlink" if member.issym() else "hardlink"
                contents = member.linkname
            entries[name] = (kind, member.mode & 0o7777, contents)
    return entries


def compare_packages(expected_archive, rebuilt_archive):
    expected = package_entries(expected_archive)
    rebuilt = package_entries(rebuilt_archive)
    missing = expected.keys() - rebuilt.keys()
    extra = rebuilt.keys() - expected.keys()
    if missing or extra:
        raise ValueError(f"Packed paths differ: missing {sorted(missing)}; extra {sorted(extra)}")
    for name in sorted(expected):
        for field, original, replacement in zip(("type", "mode", "contents"), expected[name], rebuilt[name]):
            if original != replacement:
                raise ValueError(f"Packed {field} differ for {name}")


if __name__ == "__main__":
    try:
        if sys.argv[1] == "compare-packages":
            compare_packages(*sys.argv[2:])
        else:
            validate_archive(*sys.argv[1:])
    except (OSError, tarfile.TarError, ValueError) as error:
        sys.exit(str(error))
