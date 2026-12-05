CREATE TABLE space_unit (
	code VARCHAR(32) NOT NULL, 
	kind VARCHAR(24) NOT NULL, 
	floor VARCHAR(16) NOT NULL, 
	product_type VARCHAR(32) NOT NULL, 
	rentable BOOLEAN NOT NULL, 
	id UUID NOT NULL, 
	org_id UUID NOT NULL, 
	site_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by VARCHAR(64) NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_unit_kind CHECK (kind in ('workstation_area','office','suite'))
);

CREATE INDEX ix_space_unit_org_id ON space_unit (org_id);

CREATE UNIQUE INDEX ix_space_unit_site_code ON space_unit (site_id, code);

CREATE INDEX ix_space_unit_site_floor ON space_unit (site_id, floor, product_type);

CREATE INDEX ix_space_unit_site_id ON space_unit (site_id);

CREATE TABLE space_station (
	unit_id UUID NOT NULL, 
	code VARCHAR(32) NOT NULL, 
	floor VARCHAR(16) NOT NULL, 
	product_type VARCHAR(32) NOT NULL, 
	rentable BOOLEAN NOT NULL, 
	id UUID NOT NULL, 
	org_id UUID NOT NULL, 
	site_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by VARCHAR(64) NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(unit_id) REFERENCES space_unit (id) ON DELETE CASCADE
);

CREATE INDEX ix_space_station_org_id ON space_station (org_id);

CREATE UNIQUE INDEX ix_space_station_site_code ON space_station (site_id, code);

CREATE INDEX ix_space_station_site_id ON space_station (site_id);

CREATE INDEX ix_space_station_unit ON space_station (site_id, unit_id);

CREATE TABLE space_lease (
	station_id UUID, 
	unit_id UUID, 
	start_date DATE NOT NULL, 
	end_date DATE NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	id UUID NOT NULL, 
	org_id UUID NOT NULL, 
	site_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by VARCHAR(64) NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_lease_date_order CHECK (end_date >= start_date), 
	CONSTRAINT ck_lease_single_target CHECK ((station_id is not null) <> (unit_id is not null)), 
	CONSTRAINT ck_lease_status CHECK (status in ('active','terminated','expired')), 
	FOREIGN KEY(station_id) REFERENCES space_station (id) ON DELETE CASCADE, 
	FOREIGN KEY(unit_id) REFERENCES space_unit (id) ON DELETE CASCADE
);

CREATE INDEX ix_space_lease_org_id ON space_lease (org_id);

CREATE INDEX ix_space_lease_site_id ON space_lease (site_id);

CREATE INDEX ix_space_lease_station_range ON space_lease (site_id, station_id, start_date, end_date);

CREATE INDEX ix_space_lease_unit_range ON space_lease (site_id, unit_id, start_date, end_date);

CREATE TABLE space_reservation (
	station_id UUID, 
	unit_id UUID, 
	status VARCHAR(16) NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	org_id UUID NOT NULL, 
	site_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by VARCHAR(64) NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_reservation_status CHECK (status in ('active','cancelled','expired')), 
	CONSTRAINT ck_reservation_single_target CHECK ((station_id is not null) <> (unit_id is not null)), 
	FOREIGN KEY(station_id) REFERENCES space_station (id) ON DELETE CASCADE, 
	FOREIGN KEY(unit_id) REFERENCES space_unit (id) ON DELETE CASCADE
);

CREATE INDEX ix_space_reservation_org_id ON space_reservation (org_id);

CREATE INDEX ix_space_reservation_site_id ON space_reservation (site_id);

CREATE INDEX ix_space_reservation_station ON space_reservation (site_id, station_id, expires_at);

CREATE INDEX ix_space_reservation_unit ON space_reservation (site_id, unit_id, expires_at);
