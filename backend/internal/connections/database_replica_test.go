package connections

import "testing"

func TestDatabaseReplicaNormalize(t *testing.T) {
	d, err := (Database{Host: "db.example.com", User: "ro", ReplicaHost: " Replica.Example.com. "}).Normalize()
	if err != nil || d.ReplicaHost != "replica.example.com" || d.ReplicaPort != 5432 {
		t.Fatalf("replica not normalized: %+v %v", d, err)
	}
	d, err = (Database{Host: "db.example.com", Port: 6432, User: "ro", ReplicaPort: 7}).Normalize()
	if err != nil || d.ReplicaHost != "" || d.ReplicaPort != 0 {
		t.Fatalf("a port without a host must be dropped: %+v %v", d, err)
	}
	if _, err := (Database{Host: "db.example.com", User: "ro", ReplicaHost: "bad host;x"}).Normalize(); err == nil {
		t.Fatal("a bad replica host must be refused")
	}
}
