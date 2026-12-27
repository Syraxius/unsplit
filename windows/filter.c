/* Unsplit lab only. This WDM lower disk-class filter belongs in a disposable
 * QEMU WinPE image, never a host system. The selected ATA model is synthetic. */
#include <ntddk.h>
#include <scsi.h>
#include <srb.h>
#include <srbhelper.h>
#include <ntddstor.h>
#include <ntddscsi.h>
#include "window.h"

typedef struct {
    PDEVICE_OBJECT lower;
    IO_REMOVE_LOCK lock;
    volatile LONG ready;
} DEVICE;

DRIVER_INITIALIZE DriverEntry;
static DRIVER_ADD_DEVICE attach;
static DRIVER_DISPATCH dispatch;
static IO_COMPLETION_ROUTINE finish;

static BOOLEAN fixture(PDEVICE_OBJECT pdo)
{
    WCHAR ids[512];
    ULONG size = 0;
    const WCHAR token[] = L"SCSI\\Disk______________UNSPLITLAB";
    NTSTATUS s = IoGetDeviceProperty(pdo, DevicePropertyHardwareID,
                                     sizeof(ids), ids, &size);
    if (!NT_SUCCESS(s) || size > sizeof(ids) || size % sizeof(WCHAR)) return FALSE;
    /* Hardware IDs are a MULTI_SZ. Require one whole ID, including its NUL. */
    for (ULONG i = 0; (i + RTL_NUMBER_OF(token)) * sizeof(WCHAR) <= size; i++)
        if ((!i || !ids[i - 1]) &&
            RtlCompareMemory(ids + i, token, sizeof(token)) == sizeof(token))
            return TRUE;
    return FALSE;
}

static NTSTATUS attach(PDRIVER_OBJECT driver, PDEVICE_OBJECT pdo)
{
    PDEVICE_OBJECT f;
    if (!fixture(pdo)) return STATUS_SUCCESS;
    NTSTATUS s = IoCreateDevice(driver, sizeof(DEVICE), NULL, FILE_DEVICE_DISK,
                                0, FALSE, &f);
    if (!NT_SUCCESS(s)) return s;
    DEVICE *d = f->DeviceExtension;
    IoInitializeRemoveLock(&d->lock, 'tpsU', 0, 0);
    s = IoAttachDeviceToDeviceStackSafe(f, pdo, &d->lower);
    if (!NT_SUCCESS(s)) { IoDeleteDevice(f); return s; }
    f->Flags |= d->lower->Flags & (DO_DIRECT_IO | DO_BUFFERED_IO | DO_POWER_PAGABLE);
    f->Characteristics |= d->lower->Characteristics & FILE_REMOVABLE_MEDIA;
    f->Flags &= ~DO_DEVICE_INITIALIZING;
    return STATUS_SUCCESS;
}

static NTSTATUS finish(PDEVICE_OBJECT f, PIRP irp, PVOID context)
{
    DEVICE *d = f->DeviceExtension;
    US_ACTION action = (US_ACTION)(ULONG_PTR)context;
    PIO_STACK_LOCATION sp = IoGetCurrentIrpStackLocation(irp);
    if (action == US_IO || action == US_CAPACITY) {
        PVOID srb = sp->Parameters.Scsi.Srb;
        PUCHAR cdb = (PUCHAR)SrbGetCdb(srb);
        if (action == US_IO) {
            us_restore(cdb);   /* disk.sys may retry this very same SRB */
        } else if (NT_SUCCESS(irp->IoStatus.Status) &&
                   SRB_STATUS(SrbGetSrbStatus(srb)) == SRB_STATUS_SUCCESS) {
            PUCHAR data = SrbGetDataBuffer(srb);
            if (irp->MdlAddress)
                data = MmGetSystemAddressForMdlSafe(irp->MdlAddress,
                                                     NormalPagePriority | MdlMappingNoExecute);
            if (us_capacity(cdb[0], data, SrbGetDataTransferLength(srb))) {
                InterlockedExchange(&d->ready, 1);
            } else {
                InterlockedExchange(&d->ready, 0);
                SrbSetSrbStatus(srb, SRB_STATUS_ERROR);
                irp->IoStatus.Status = STATUS_DEVICE_CONFIGURATION_ERROR;
                irp->IoStatus.Information = 0;
            }
        }
    }
    if (irp->PendingReturned) IoMarkIrpPending(irp);
    IoReleaseRemoveLock(&d->lock, irp);
    return STATUS_CONTINUE_COMPLETION;
}

static NTSTATUS fail(PIRP irp, NTSTATUS s)
{
    irp->IoStatus.Status = s;
    irp->IoStatus.Information = 0;
    IoCompleteRequest(irp, IO_NO_INCREMENT);
    return s;
}

static NTSTATUS dispatch(PDEVICE_OBJECT f, PIRP irp)
{
    DEVICE *d = f->DeviceExtension;
    PIO_STACK_LOCATION sp = IoGetCurrentIrpStackLocation(irp);
    US_ACTION action = US_PASSTHROUGH;
    NTSTATUS s = IoAcquireRemoveLock(&d->lock, irp);
    if (!NT_SUCCESS(s)) return fail(irp, s);
    if (sp->MajorFunction == IRP_MJ_PNP && sp->MinorFunction == IRP_MN_REMOVE_DEVICE) {
        IoSkipCurrentIrpStackLocation(irp);
        s = IoCallDriver(d->lower, irp);
        IoReleaseRemoveLockAndWait(&d->lock, irp);
        IoDetachDevice(d->lower);
        IoDeleteDevice(f);
        return s;
    }
    if (sp->MajorFunction == IRP_MJ_SCSI) {
        PVOID srb = sp->Parameters.Scsi.Srb;
        if (srb && SrbGetSrbFunction(srb) == SRB_FUNCTION_EXECUTE_SCSI) {
            action = us_command((PUCHAR)SrbGetCdb(srb), SrbGetCdbLength(srb),
                                SrbGetDataTransferLength(srb));
            if (action == US_IO && !d->ready) {
                us_restore((PUCHAR)SrbGetCdb(srb));
                action = US_REJECT;
            }
            if (action == US_REJECT) SrbSetSrbStatus(srb, SRB_STATUS_INVALID_REQUEST);
        }
    } else if (sp->MajorFunction == IRP_MJ_DEVICE_CONTROL) {
        switch (sp->Parameters.DeviceIoControl.IoControlCode) {
        case IOCTL_SCSI_PASS_THROUGH: case IOCTL_SCSI_PASS_THROUGH_DIRECT:
        case IOCTL_SCSI_PASS_THROUGH_EX: case IOCTL_SCSI_PASS_THROUGH_DIRECT_EX:
        case IOCTL_ATA_PASS_THROUGH: case IOCTL_ATA_PASS_THROUGH_DIRECT:
        case IOCTL_STORAGE_PROTOCOL_COMMAND: case IOCTL_STORAGE_MANAGE_DATA_SET_ATTRIBUTES:
            action = US_REJECT;
            break;
        }
    } else if (sp->MajorFunction == IRP_MJ_READ || sp->MajorFunction == IRP_MJ_WRITE) {
        action = US_REJECT; /* this layer expects CDBs only */
    }
    if (action == US_REJECT) {
        IoReleaseRemoveLock(&d->lock, irp);
        return fail(irp, STATUS_NOT_SUPPORTED);
    }
    IoCopyCurrentIrpStackLocationToNext(irp);
    IoSetCompletionRoutine(irp, finish, (PVOID)(ULONG_PTR)action, TRUE, TRUE, TRUE);
    return IoCallDriver(d->lower, irp);
}

NTSTATUS DriverEntry(PDRIVER_OBJECT driver, PUNICODE_STRING path)
{
    UNREFERENCED_PARAMETER(path);
    driver->DriverExtension->AddDevice = attach;
    for (ULONG i = 0; i <= IRP_MJ_MAXIMUM_FUNCTION; i++)
        driver->MajorFunction[i] = dispatch;
    return STATUS_SUCCESS;
}
