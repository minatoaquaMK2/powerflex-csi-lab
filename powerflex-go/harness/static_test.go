//go:build pfdst && !pfsearch

package service

func labChoose(mask int) {
	if mask != 0 {
		panic("static candidate does not accept knobs")
	}
}
