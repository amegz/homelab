# Окружение утилит ZFS в поде (source). Бинарники zpool/zfs берём из образа расширения siderolabs/zfs (image volume /ext):
# версия = версии модуля на ноде. Они собраны под musl -> запускаются в alpine с libcrypto/libblkid/libuuid.
# /scripts первым в PATH: там обёртки-предохранители `zpool` и `zfs` (настоящие бинарники — только по абсолютному пути $ZFS_BIN).
export LD_LIBRARY_PATH=/ext/rootfs/usr/local/lib
export ZFS_BIN=/ext/rootfs/usr/local/sbin
export PATH=/scripts:/usr/sbin:/usr/bin:/sbin:/bin
