package byok

import (
	"bytes"
	"context"
	"fmt"
	"io"

	"aiworkforce/backend/internal/objstore"
)

// EncryptedStore wraps an object store so the files of a company that has its own key are sealed at rest under it. Writes of such
// a company are sealed; reads open what is sealed (and fail closed, with ErrKeyRevoked, when the company revoked its key). The
// object key is part of what is sealed (AAD): a sealed file copied to another key or another company does not open.
//
// Files written before the company enabled its key stay as they were (they are not sealed) until they are written again.
// Companies without a key of their own pass through untouched.
type EncryptedStore struct {
	Inner objstore.Store
	M     *Manager
}

var _ objstore.Store = (*EncryptedStore)(nil)

func (e *EncryptedStore) sealed(ctx context.Context, key string) (org string, yes bool, err error) {
	org = objstore.OrgOf(key)
	if org == "" || e.M == nil {
		return "", false, nil
	}
	has, err := e.M.Has(ctx, org)
	return org, has, err
}

// Put seals the object when its company has a key of its own.
func (e *EncryptedStore) Put(ctx context.Context, key string, r io.Reader, size int64, o objstore.PutOptions) (objstore.Info, error) {
	org, yes, err := e.sealed(ctx, key)
	if err != nil {
		return objstore.Info{}, err
	}
	if !yes {
		return e.Inner.Put(ctx, key, r, size, o)
	}
	max := o.MaxBytes
	if size >= 0 {
		max = size
	} else if max <= 0 {
		max = 1 << 30
	}
	plain, err := objstore.ReadAllBounded(r, max)
	if err != nil {
		return objstore.Info{}, err
	}
	if size >= 0 && int64(len(plain)) != size {
		return objstore.Info{}, io.ErrUnexpectedEOF
	}
	sum := objstore.SumBytes(plain)
	if o.SHA256 != "" && o.SHA256 != sum {
		return objstore.Info{}, fmt.Errorf("objstore: the body does not match the digest")
	}
	blob, err := e.M.Seal(ctx, org, key, plain)
	if err != nil {
		return objstore.Info{}, err
	}
	o.SHA256, o.MaxBytes = "", int64(len(blob))
	info, err := e.Inner.Put(ctx, key, bytes.NewReader(blob), int64(len(blob)), o)
	if err != nil {
		return objstore.Info{}, err
	}
	info.Size, info.SHA256 = int64(len(plain)), sum
	return info, nil
}

// Get opens a sealed object. Anything that starts with the sealed header goes through the key, whoever asks: a revoked company
// is refused, never handed ciphertext as if it were the file.
func (e *EncryptedStore) Get(ctx context.Context, key string) (io.ReadCloser, objstore.Info, error) {
	rc, info, err := e.Inner.Get(ctx, key)
	if err != nil {
		return nil, info, err
	}
	head := make([]byte, len(Magic))
	n, _ := io.ReadFull(rc, head)
	if !IsSealed(head[:n]) {
		return &replay{Reader: io.MultiReader(bytes.NewReader(head[:n]), rc), Closer: rc}, info, nil
	}
	defer rc.Close()
	rest, err := io.ReadAll(rc)
	if err != nil {
		return nil, info, err
	}
	org := objstore.OrgOf(key)
	if org == "" || e.M == nil {
		return nil, info, ErrNotEnabled
	}
	plain, err := e.M.Open(ctx, org, key, append(head[:n:n], rest...))
	if err != nil {
		return nil, info, err
	}
	info.Size, info.SHA256 = int64(len(plain)), objstore.SumBytes(plain)
	return io.NopCloser(bytes.NewReader(plain)), info, nil
}

type replay struct {
	io.Reader
	io.Closer
}

// Head reports the size the file will have once opened (the sealed size minus what sealing added).
func (e *EncryptedStore) Head(ctx context.Context, key string) (objstore.Info, error) {
	info, err := e.Inner.Head(ctx, key)
	if err != nil {
		return info, err
	}
	if _, yes, _ := e.sealed(ctx, key); yes && info.Size >= Overhead {
		// a sealed object has the header: only then is the size corrected (a pre-BYOK file keeps its own)
		rc, _, gerr := e.Inner.Get(ctx, key)
		if gerr == nil {
			head := make([]byte, len(Magic))
			n, _ := io.ReadFull(rc, head)
			rc.Close()
			if IsSealed(head[:n]) {
				info.Size -= Overhead
				info.SHA256 = "" // the digest on record is the sealed bytes'
			}
		}
	}
	return info, nil
}

// Delete removes the object (sealed or not).
func (e *EncryptedStore) Delete(ctx context.Context, key string) error {
	return e.Inner.Delete(ctx, key)
}
