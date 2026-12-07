# Reproducible reference environment for BioinfoAgent Skills.
#
# The skills are deliberately designed to run on the Python standard library
# alone, so this image is NOT required to use them. It exists for the two cases
# where a plain checkout is not enough:
#
#   1. a workflow needs the optional scientific stack (scanpy, MDAnalysis, ...)
#   2. you want a pinned, disposable environment instead of installing into your
#      own Python — for CI, for a reviewer reproducing a figure, or for a
#      machine you do not want to pollute.
#
# Build:  docker build -t bioinfoagent-skills .
# List:   docker run --rm bioinfoagent-skills
# Run a skill against your own data:
#         docker run --rm -v "$PWD":/work -w /work bioinfoagent-skills \
#             python skills/protein-structure/scripts/analyze_structure.py --help

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /opt/bioinfoagent

# Only what the optional backends genuinely shell out to. Every extra system
# package is another thing that can rot, so the list stays short on purpose.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates git \
 && rm -rf /var/lib/apt/lists/*

# Copy the metadata first so the dependency layer is cached independently of
# skill edits — editing a SKILL.md should not invalidate the pip layer.
COPY pyproject.toml README.md LICENSE ./
COPY packages ./packages

RUN pip install --upgrade pip setuptools wheel \
 && pip install -e ".[all]"

# Skills are package data, not Python packages: they are copied after the
# dependency layer for the same caching reason.
COPY skills ./skills
COPY scripts ./scripts

# Fail the build, not the user's first run, if the install is broken.
RUN bioagent --list > /dev/null

# No ENTRYPOINT: the image is used both as `bioagent ...` and as a plain Python
# environment for `python skills/<name>/scripts/<entry>.py ...`.
CMD ["bioagent", "--list"]
