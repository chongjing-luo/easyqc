"""Code templates that come with EasyQC.

They are read-only and the same on every computer. A changed copy is saved as an
ordinary template, in the project or in the installation. The code, its comments
and its messages are in English, whatever the interface language is.
"""

from __future__ import annotations

from core.list_generator import LIST_CODE, ListGeneratorScript

_READ_FROM_BIDS = r'''# List the files of a BIDS dataset: one row per NIfTI file (.nii and .nii.gz).
# Needs the constant BIDS_ROOT (or BIDS_DIR, in upper or lower case): the root folder
# of the dataset, i.e. the folder that contains sub-*.
#
# Columns:
#   easyqcid    <sub>_<session>_<mod><two-digit number>, e.g. 001_rest01, 01_02_rest01
#   <key>       one column per key-value field of the file name, in order of first
#               appearance: sub-001 -> sub = 001, task-rest -> task = rest;
#               empty when the file name does not have the field
#   suffix      last part of the file name (the BIDS suffix), e.g. T1w, bold, dwi
#   ext         file extension, e.g. nii.gz, nii
#   mod         data type folder, e.g. anat, func
#   path2file   folder of the file, relative to BIDS_ROOT, e.g. sub-001/ses-02/func
#   filename    file name, e.g. sub-001_ses-02_task-rest_run-1_bold.nii.gz
#
# <mod> in easyqcid is anat for T1w and T2w, <label> for files with task-<label>, and
# the suffix itself otherwise (e.g. dwi).
# The number is run-<index>, zero-padded, when the file name has it. Otherwise files are
# counted in file-name order within the same subject, session and <mod>: T1w and T2w
# become ..._anat01 and ..._anat02.
# easyqcid is the column EasyQC requires: the unique identifier of an item.

constant = next(
    (key for key in const if str(key).lower() in ("bids_root", "bids_dir")),
    None,
)
if constant is None:
    raise ValueError(
        'Add the constant BIDS_ROOT under "Constants" first: '
        "the root folder of the BIDS dataset (the folder that contains sub-*)"
    )
root = Path(const[constant])
if not root.is_dir():
    raise ValueError(f"The constant {constant} is not a folder: {root}")

EXTS = (".nii.gz", ".nii")
FIXED_COLUMNS = ["easyqcid", "suffix", "ext", "mod", "path2file", "filename"]


def natural_key(text):
    # Sort sub-2 before sub-10 and run-2 before run-10
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", text)]


def split_fields(name):
    """File name -> (key-value fields [(key, value), ...], suffix, extension)
    e.g. sub-001_task-rest_bold.nii.gz -> ([("sub", "001"), ("task", "rest")], "bold", "nii.gz")"""
    ext = next((e for e in EXTS if name.endswith(e)), "")
    tokens = name[: len(name) - len(ext)].split("_")
    entities = []
    for token in tokens[:-1]:
        key, sep, value = token.partition("-")
        if not (key and sep and value):
            raise ValueError(f"File name {name}: {token} is not a key-value field such as sub-001")
        entities.append((key, value))
    return entities, tokens[-1], ext[1:]  # Extension without the leading dot: nii.gz, nii


files = sorted(
    (p for ext in EXTS for p in root.rglob("*" + ext) if p.is_file()),
    key=lambda p: natural_key(p.relative_to(root).as_posix()),
)
if not files:
    raise ValueError(f"No NIfTI files (.nii or .nii.gz) found under {root}")

entity_columns = []  # Columns of the key-value fields, in order of first appearance
counted = {}  # (sub, session, mod) -> files counted so far, for files without run-<index>
entries = []
for file in files:
    entities, suffix, ext = split_fields(file.name)
    fields = dict(entities)
    if len(fields) != len(entities):
        raise ValueError(f"File {file} repeats a field: {[key for key, _ in entities]}")
    for column in fields:
        if column in FIXED_COLUMNS:
            raise ValueError(f"File {file}: the field {column} has the name of a fixed column")
    for key, _ in entities:
        if key not in entity_columns:
            entity_columns.append(key)

    sub, session = fields.get("sub", ""), fields.get("ses", "")
    if suffix in ("T1w", "T2w"):
        modality = "anat"
    else:
        modality = fields.get("task") or suffix
    # Number: run-<index> if present, otherwise the count within subject, session and <mod>
    counted[(sub, session, modality)] = counted.get((sub, session, modality), 0) + 1
    number = fields.get("run") or str(counted[(sub, session, modality)])
    prefix = f"{sub}_{session}" if session else sub
    folders = file.parent.relative_to(root).parts
    entries.append(
        {
            "easyqcid": f"{prefix}_{modality}{number.zfill(2)}",
            **fields,
            "suffix": suffix,
            "ext": ext,
            "mod": next((part for part in folders if not part.startswith(("sub-", "ses-"))), ""),
            "path2file": file.parent.relative_to(root).as_posix(),
            "filename": file.name,
        }
    )

# Fields that a file name does not have stay empty (e.g. task of an anatomical image)
rows = [
    {
        "easyqcid": entry["easyqcid"],
        **{column: entry.get(column, "") for column in entity_columns},
        "suffix": entry["suffix"],
        "ext": entry["ext"],
        "mod": entry["mod"],
        "path2file": entry["path2file"],
        "filename": entry["filename"],
    }
    for entry in entries
]
df = pd.DataFrame(
    rows,
    columns=["easyqcid", *entity_columns, "suffix", "ext", "mod", "path2file", "filename"],
)

# easyqcid identifies an item: stop when it is repeated or has unsupported characters
duplicates = sorted(set(df.loc[df["easyqcid"].duplicated(), "easyqcid"]))
if duplicates:
    shown = df[df["easyqcid"].isin(duplicates[:5])]
    raise ValueError(
        "Repeated easyqcid (several files share the same <mod> and number):\n"
        + shown[["easyqcid", "path2file", "filename"]].to_string(index=False)
    )
invalid = df.loc[
    ~df["easyqcid"].str.fullmatch(r"[A-Za-z0-9_.-]{1,128}"), "easyqcid"
]
if len(invalid):
    raise ValueError(
        "These easyqcid values have characters EasyQC does not support, "
        "or more than 128 characters:\n" + "\n".join(invalid.head(10))
    )

print(f"{root}: {len(df)} NIfTI files")
print("Columns: " + ", ".join(df.columns))
print(df["mod"].value_counts().sort_index().to_string())
'''

READ_FROM_BIDS = ListGeneratorScript(
    "python",
    _READ_FROM_BIDS,
    name="ReadFromBIDS",
    description=(
        "One row per NIfTI file of a BIDS dataset. "
        "Needs the constant BIDS_ROOT or BIDS_DIR: the folder that contains sub-*."
    ),
)

# Kind of code -> its built-in templates.
BUILTIN_TEMPLATES: dict[str, tuple[ListGeneratorScript, ...]] = {
    LIST_CODE: (READ_FROM_BIDS,),
}


def builtin_templates(kind: str) -> tuple[ListGeneratorScript, ...]:
    """The built-in templates of one kind of code; empty when it has none."""

    return BUILTIN_TEMPLATES.get(kind, ())
