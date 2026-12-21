// Temporary Linux/arm64 verifier. Isolated NIC without any network backend. No host disks.
#import <Virtualization/Virtualization.h>
#import <Foundation/Foundation.h>
@interface Observer : NSObject<VZVirtualMachineDelegate>
@end
@implementation Observer
- (void)guestDidStopVirtualMachine:(VZVirtualMachine *)vm { exit(0); }
- (void)virtualMachine:(VZVirtualMachine *)vm didStopWithError:(NSError *)error {
    NSLog(@"Guest error %@", error); exit(2);
}
@end
static VZVirtualMachine *vm;
static Observer *observer;
static NSURL *path(const char *name) {
    return [[NSURL fileURLWithPath:[NSString stringWithUTF8String:name]] absoluteURL];
}
static VZVirtioFileSystemDeviceConfiguration *share(NSString *tag, const char *folder, BOOL ro) {
    VZVirtioFileSystemDeviceConfiguration *fs = [[VZVirtioFileSystemDeviceConfiguration alloc] initWithTag:tag];
    VZSharedDirectory *dir = [[VZSharedDirectory alloc] initWithURL:path(folder) readOnly:ro];
    fs.share = [[VZSingleDirectoryShare alloc] initWithDirectory:dir];
    return fs;
}
int main(int argc,const char **argv) {
    if (argc != 5 || !VZVirtualMachine.supported) return 3;
    @autoreleasepool {
        VZVirtualMachineConfiguration *cfg = [VZVirtualMachineConfiguration new];
        VZLinuxBootLoader *loader = [[VZLinuxBootLoader alloc] initWithKernelURL:path(argv[1])];
        loader.initialRamdiskURL = path(argv[2]);
        loader.commandLine = @"console=hvc0 panic=-1 loglevel=3 rdinit=/init";
        cfg.bootLoader = loader;
        cfg.CPUCount = 4;
        cfg.memorySize = 3ULL<<30;
        cfg.entropyDevices = @[[[VZVirtioEntropyDeviceConfiguration alloc] init]];
        cfg.networkDevices = @[[[VZVirtioNetworkDeviceConfiguration alloc] init]];
        VZVirtioConsoleDeviceSerialPortConfiguration *port = [[VZVirtioConsoleDeviceSerialPortConfiguration alloc] init];
        port.attachment = [[VZFileHandleSerialPortAttachment alloc] initWithFileHandleForReading:nil
                                  fileHandleForWriting:[NSFileHandle fileHandleWithStandardOutput]];
        cfg.serialPorts = @[port];
        cfg.directorySharingDevices = @[share(@"cases",argv[3],YES), share(@"results",argv[4],NO)];
        NSError *err = nil;
        if (![cfg validateWithError:&err]) { NSLog(@"Invalid config %@",err);return 2; }
        vm = [[VZVirtualMachine alloc] initWithConfiguration:cfg];
        observer = [Observer new];
        vm.delegate = observer;
        [vm startWithCompletionHandler:^(NSError *err) {
            if(err) { NSLog(@"Start error %@",err); exit(2); }
        }];
        dispatch_main();
    }
}
