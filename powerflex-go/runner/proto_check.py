"""Optional independent regeneration. Run with grpcio-tools and protobuf."""

import ast
import hashlib
import json
import re
import sys
from importlib.metadata import version
from pathlib import Path

from google.protobuf import descriptor_pb2 as pb
from grpc_tools import __file__ as grpcfile
from grpc_tools import protoc

d = Path(sys.argv[1]).resolve() / "build"
common = d / "common"
dest = d / "compiled.pb"
r = protoc.main(
    [
        "protoc",
        "-I" + str(common),
        "-I" + str(Path(grpcfile).parent / "_proto"),
        "--descriptor_set_out=" + str(dest),
        str(common / "common.proto"),
    ]
)
if r:
    raise SystemExit(r)
s = (common / "common.pb.go").read_text().split("const file_common_proto_rawDesc = ")[1].split("\n\n")[0]
raw = b"".join(ast.literal_eval("b" + item) for item in re.findall(r'"(?:[^"\\]|\\.)*"', s))
compiled = pb.FileDescriptorSet.FromString(dest.read_bytes()).file[0].SerializeToString()
if raw != compiled:
    raise SystemExit("descriptor drift")
evidence = {
    "grpcio-tools": version("grpcio-tools"),
    "protobuf": version("protobuf"),
    "descriptor_bytes": len(raw),
    "sha256": hashlib.sha256(compiled).hexdigest(),
    "identical": True,
}
print(json.dumps(evidence, indent=2))
