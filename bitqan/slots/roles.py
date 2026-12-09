#
# roles.py: the slots' roles, plain data
#
# Copyright (c) 2026 Milosch Meriac <meriac@bitqan.ae>
#    developed at Bitqan Systems Design (bitqan.ae)
#         From Idea to Manufacturable Product
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0
#
#
# The slots' users by number (ARCH-003): the block and bitqan/system
# join the users by these names, and software gets them as the build
# constants of the register block slot (SLOT_TEST to SLOT_SPECTRUM). No
# other source holds a slot's number. Slots 4 to 7 have no user; there
# are NET_SLOT_COUNT slots in all (bitqan/net).

# The slots, by their users.
SLOT_TEST = 0               # The Test Stream, inside the block.
SLOT_IQ = 1                 # The IQ stream.
SLOT_DOWNMIX = 2            # The downmixers.
SLOT_SPECTRUM = 3           # The spectrum engine.

# The slots whose user receives: only these have an rx stream. A slot
# outside it takes what it receives, counts it and discards it.
SLOT_RECEIVERS = (SLOT_TEST, SLOT_IQ)

# The slots whose user sends: only these have a tx stream and a status.
SLOT_SENDERS = (SLOT_TEST, SLOT_IQ, SLOT_DOWNMIX, SLOT_SPECTRUM)
