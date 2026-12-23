@import UIKit;
#include <dlfcn.h>

extern CFTypeRef SecTaskCreateFromSelf(CFAllocatorRef allocator);
extern CFTypeRef SecTaskCopyValueForEntitlement(CFTypeRef task, CFStringRef key, CFErrorRef *error);
typedef char *(*GroupPathLookup)(const char *identifier, uint64_t *error);

static id Entitlement(NSString *key) {
    CFTypeRef task = SecTaskCreateFromSelf(NULL);
    if (!task) return nil;
    id value = CFBridgingRelease(SecTaskCopyValueForEntitlement(task, (__bridge CFStringRef)key, NULL));
    CFRelease(task);
    return value;
}

static NSString *Mode(void) {
    return getenv("LC_HOME_PATH") ? @"guest" : @"standalone";
}

static NSString *PathFromPublicAPI(NSString *group) {
    NSURL *url = [NSFileManager.defaultManager containerURLForSecurityApplicationGroupIdentifier:group];
    return url.path;
}

static NSString *PathFromSystem(NSString *group, uint64_t *error) {
    GroupPathLookup lookup = (GroupPathLookup)dlsym(RTLD_DEFAULT, "container_create_or_lookup_app_group_path_by_app_group_identifier");
    if (!lookup) return nil;
    char *path = lookup(group.UTF8String, error);
    if (!path) return nil;
    NSString *result = @(path);
    free(path);
    return result;
}

static NSDictionary *ExchangeMarkers(NSString *container) {
    if (!container) return @{@"writable": @NO};
    NSFileManager *files = NSFileManager.defaultManager;
    NSString *folder = [container stringByAppendingPathComponent:@"GroupProbe"];
    NSString *own = [folder stringByAppendingPathComponent:[Mode() stringByAppendingString:@".txt"]];
    NSString *stamp = [NSString stringWithFormat:@"%@ %@", Mode(), NSUUID.UUID.UUIDString];
    NSError *error = nil;
    [files createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:&error];
    BOOL wrote = !error && [stamp writeToFile:own atomically:YES encoding:NSUTF8StringEncoding error:&error];
    NSMutableDictionary *markers = [NSMutableDictionary dictionary];
    for (NSString *name in [files contentsOfDirectoryAtPath:folder error:nil]) {
        NSString *file = [folder stringByAppendingPathComponent:name];
        markers[name] = [NSString stringWithContentsOfFile:file encoding:NSUTF8StringEncoding error:nil] ?: @"unreadable";
    }
    return @{
        @"writable": @(wrote && [markers[own.lastPathComponent] isEqual:stamp]),
        @"markers": markers,
        @"error": error.localizedDescription ?: @"",
    };
}

static NSDictionary *ProbeDefaults(NSString *requested, NSString *realGroup, NSString *realPath) {
    NSUserDefaults *defaults = [[NSUserDefaults alloc] initWithSuiteName:requested];
    NSString *key = [NSString stringWithFormat:@"GroupProbe.%@.%@", Mode(), [requested isEqual:realGroup] ? @"full" : @"short"];
    NSString *value = NSUUID.UUID.UUIDString;
    [defaults setObject:value forKey:key];
    CFPreferencesAppSynchronize((__bridge CFStringRef)requested);
    [defaults synchronize];
    NSMutableArray *seen = [NSMutableArray array];
    for (NSString *name in defaults.dictionaryRepresentation) {
        if ([name hasPrefix:@"GroupProbe."]) [seen addObject:[name substringFromIndex:@"GroupProbe.".length]];
    }
    NSString *plist = [realPath stringByAppendingFormat:@"/Library/Preferences/%@.plist", realGroup];
    NSDictionary *stored = realPath ? [NSDictionary dictionaryWithContentsOfFile:plist] : nil;
    return @{@"seen": [seen sortedArrayUsingSelector:@selector(compare:)], @"inRealContainer": @([stored[key] isEqual:value])};
}

static NSDictionary *ProbeGroup(NSString *requested, NSString *realGroup) {
    uint64_t lookupError = 0;
    NSString *publicPath = PathFromPublicAPI(requested);
    NSString *systemPath = PathFromSystem(realGroup, &lookupError);
    BOOL same = publicPath && systemPath && [publicPath.stringByResolvingSymlinksInPath isEqual:systemPath.stringByResolvingSymlinksInPath];
    return @{
        @"group": requested,
        @"publicPath": publicPath ?: @"nil",
        @"systemPath": systemPath ?: @"nil",
        @"systemError": @(lookupError),
        @"samePath": @(same),
        @"publicFiles": ExchangeMarkers(publicPath),
        @"systemFiles": ExchangeMarkers(systemPath),
        @"defaults": ProbeDefaults(requested, realGroup, systemPath),
    };
}

static NSDictionary *RunProbe(void) {
    NSString *team = Entitlement(@"com.apple.developer.team-identifier") ?: @"NOTEAM";
    NSMutableArray *results = [NSMutableArray array];
    for (NSString *base in @[@"group.eu.seiry.tech", @"group.com.SideStore.SideStore", @"group.com.rileytestut.AltStore", @"group.tech.seiry.undeclared"]) {
        NSString *realGroup = [base stringByAppendingPathExtension:team];
        [results addObject:ProbeGroup(base, realGroup)];
        [results addObject:ProbeGroup(realGroup, realGroup)];
    }
    return @{
        @"mode": Mode(),
        @"entitledGroups": Entitlement(@"com.apple.security.application-groups") ?: @[],
        @"results": results,
    };
}

static NSString *Mark(id value) {
    return [value boolValue] ? @"YES" : @"no";
}

static NSString *Describe(NSDictionary *report) {
    NSMutableString *text = [NSMutableString stringWithFormat:@"mode: %@\nsigned groups: %lu\n", report[@"mode"], (unsigned long)[report[@"entitledGroups"] count]];
    for (NSDictionary *result in report[@"results"]) {
        NSArray *markers = [[result[@"publicFiles"][@"markers"] allKeys] sortedArrayUsingSelector:@selector(compare:)];
        [text appendFormat:@"\n%@\n", result[@"group"]];
        [text appendFormat:@" API=real:%@  API r/w:%@  system r/w:%@\n", Mark(result[@"samePath"]), Mark(result[@"publicFiles"][@"writable"]), Mark(result[@"systemFiles"][@"writable"])];
        [text appendFormat:@" files: %@\n", [markers componentsJoinedByString:@", "] ?: @"none"];
        [text appendFormat:@" defaults=real:%@  seen: %@\n", Mark(result[@"defaults"][@"inRealContainer"]), [result[@"defaults"][@"seen"] componentsJoinedByString:@", "]];
    }
    return text;
}

@interface ProbeViewController : UIViewController
@end

@implementation ProbeViewController {
    UITextView *_output;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = @"Group Probe";
    self.navigationItem.rightBarButtonItem = [[UIBarButtonItem alloc] initWithBarButtonSystemItem:UIBarButtonSystemItemRefresh target:self action:@selector(run)];
    _output = [[UITextView alloc] initWithFrame:self.view.bounds];
    _output.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    _output.editable = NO;
    _output.font = [UIFont monospacedSystemFontOfSize:11 weight:UIFontWeightRegular];
    [self.view addSubview:_output];
    [self run];
}

- (void)run {
    NSDictionary *report = RunProbe();
    NSString *documents = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
    NSData *json = [NSJSONSerialization dataWithJSONObject:report options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys error:nil];
    [json writeToFile:[documents stringByAppendingPathComponent:@"report.json"] atomically:YES];
    _output.text = Describe(report);
}

@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property (nonatomic, strong) UIWindow *window;
@end

@implementation SceneDelegate

- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [[UINavigationController alloc] initWithRootViewController:[ProbeViewController new]];
    [self.window makeKeyAndVisible];
}

@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end

@implementation AppDelegate

- (UISceneConfiguration *)application:(UIApplication *)application configurationForConnectingSceneSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    UISceneConfiguration *configuration = [[UISceneConfiguration alloc] initWithName:nil sessionRole:session.role];
    configuration.delegateClass = SceneDelegate.class;
    return configuration;
}

@end

int main(int argc, char *argv[]) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(AppDelegate.class));
    }
}
