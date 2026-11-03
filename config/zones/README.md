# Zone catalog

Known search zones for mission proposals and manual missions (M1-MIS01). Each file is one zone: its `mission_enu` polygon (metres, origin at the UAV's PX4 local origin), the UAVs allowed to fly it, and hard `caps` on altitude, speed and simulated duration. The backend validates every file at startup and refuses proposals or edits that name an unknown zone, a UAV outside `uav_ids`, or limits beyond the caps (`out_of_envelope`).

Changing a zone is a reviewed code change. `fixtures/zones/` holds illustrative examples only.
